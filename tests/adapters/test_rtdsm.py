"""Philadelphia Fed Real-Time Data Set (RTDSM): Records, Available-at and Gaps from the real sample
(``samples/rtdsm``: the PCPI vintage matrix, its first/second/third file and the Wayback copy of
BLS's CPI release archive page) run over several vintage windows, and, for GDP, from workbook
cells and page lines copied from the Philadelphia Fed's and BEA's files (each named where used)."""

from __future__ import annotations

import io
import json
import shutil
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.rtdsm.adapter import BEA_LATE, RtdsmAdapter, bea_file, vintage_month
from worldreset.adapters.rtdsm.bls_releases import read_archive
from worldreset.adapters.wayback import read_copy
from worldreset.core.models import AdapterRun, Record

REPO = Path(__file__).resolve().parents[2]
SAMPLE = REPO / "samples" / "rtdsm"
CAPTURED = datetime(2026, 11, 13, tzinfo=UTC)
XLSX = "https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/real-time-data/data-files/xlsx/"


def _sample_run(**window: Any) -> AdapterRun:
    """The sample's own selection, or the same captures read over another window."""
    selection = json.loads((SAMPLE / "selection.json").read_text()) | window
    return RtdsmAdapter(SAMPLE, selection).run(run_id="test")


def _by_id(run: AdapterRun) -> dict[str, Record]:
    return {record.record_id: record for record in run.records}


def test_bls_vintages_open_at_the_release_of_their_newest_month() -> None:
    run = _sample_run()
    records = _by_id(run)
    # PCPI25M10's newest month is September 2025, whose CPI BLS's archive page dates 2025-10-24
    # (cpi_10242025.htm): 08:30 New York, EDT. The vintage label alone would say mid-October.
    first = records["rtdsm:PCPI:2025:09:PCPI25M10"]
    assert first.available_at == datetime(2025, 10, 24, 12, 30, tzinfo=UTC)
    assert first.availability.reference.startswith(
        "https://web.archive.org/web/20261101113853id_/https://www.bls.gov/bls/news-release/cpi.htm"
        "#2025-09;first_release=2025-10-24;")
    # PCPI25M11 adds no month (October 2025 CPI was never collected) and changes nothing.
    assert not [r for r in records if r.endswith("PCPI25M11")]
    # PCPI25M12 prints November (released 2025-12-18, 08:30 EST) and leaves October empty
    # between printed months: a not_published Record citing BLS's own line.
    hole = records["rtdsm:PCPI:2025:10:PCPI25M12"]
    assert hole.available_at == datetime(2025, 12, 18, 13, 30, tzinfo=UTC)
    assert (hole.payload["kind"], hole.payload["value"], hole.payload["flag"]) == \
        ("missing", None, "not_published")
    assert hole.availability.reference.endswith(
        ";not_published=October 2025 Consumer Price Index – Not published because of 2025 lapse "
        "in federal government appropriations")
    assert run.extras["not_published"] == ["rtdsm:PCPI:2025:10:PCPI25M12"]
    november = records["rtdsm:PCPI:2025:11:PCPI25M12"].payload
    assert (november["value"], november["change"]) == (325.031, None)   # no month before it
    # A trailing #N/A is "not yet released": no Record for December.
    assert not [r for r in records if ":2025:12:" in r]
    assert (len(run.records), run.gaps) == (23, ())
    assert run.extras["diagonal_check"]["PCPI"] == \
        {"checked": 1, "matched": 1, "excluded_masked": 1, "mismatches": []}


def test_a_revision_is_a_new_version_and_a_moved_change_is_not_a_revision() -> None:
    # PCPI18M2 carries the seasonal factors BLS revised with January 2018's CPI (2018-02-14).
    records = _by_id(_sample_run(first_vintage="2018-01", last_vintage="2018-02",
                                 first_observation="2015:07", check_files={}))
    before, revised = records["rtdsm:PCPI:2015:08:PCPI18M1"], records["rtdsm:PCPI:2015:08:PCPI18M2"]
    assert revised.logical_key == before.logical_key == "PCPI:2015:08"
    assert (before.payload["value"], revised.payload["value"]) == (237.811, 237.989)
    assert revised.available_at == datetime(2018, 2, 14, 13, 30, tzinfo=UTC)
    assert (before.payload["flag"], revised.payload["flag"]) == (None, "revision")
    # September 2015 keeps its level; only its change moves, because August was revised. It is a
    # new version (the change is computed inside the vintage) but not a revision of the value.
    old, moved = records["rtdsm:PCPI:2015:09:PCPI18M1"], records["rtdsm:PCPI:2015:09:PCPI18M2"]
    assert old.payload["value"] == moved.payload["value"] == 237.467
    assert (old.payload["change"], moved.payload["change"]) == (-0.1447, -0.2193)
    assert moved.payload["flag"] is None


def test_vintages_sort_by_expanded_year_and_an_undated_newest_month_is_a_gap() -> None:
    run = _sample_run(first_vintage="1999-05", last_vintage="2000-02",
                      first_observation="1999:01", check_files={})
    # As text, PCPI00M1 would sort before PCPI99M5.
    assert run.extras["vintages"]["PCPI"] == [f"PCPI99M{m}" for m in range(5, 13)] + \
        ["PCPI00M1", "PCPI00M2"]
    # BLS's page names April 1999 CPI's file with a two-digit year (cpi_051499.txt), which the
    # reader does not date: PCPI99M5 is a Gap, and its observations open with PCPI99M6, at
    # May's release (cpi_06161999.txt).
    assert [(g.locator, g.reason, g.vintage_range) for g in run.gaps] == \
        [("pcpiMvMd.xlsx", "bls_release_unknown:1999:04", ("PCPI99M5", "PCPI99M5"))]
    january = [r for r in run.records if r.payload["observation"] == "1999:01"]
    assert min(r.native_order for r in january) == "1999-06"
    assert min(r.available_at for r in run.records) == datetime(1999, 6, 16, 12, 30, tzinfo=UTC)


def test_bls_archive_page_names_first_releases_not_the_commented_schedule() -> None:
    copy = read_copy(partial(load_capture, SAMPLE), "wayback/20261101113853/cpi.htm").decode()
    cpi = read_archive(copy, "cpi", "copy")
    assert (cpi.first_release["2025-09"], cpi.first_release["2025-11"]) == \
        (date(2025, 10, 24), date(2025, 12, 18))
    assert "2025-10" not in cpi.first_release and "2025-10" in cpi.not_published
    # Lines of the Wayback copy of empsit.htm of 2026-11-01: the next release, still five days
    # away, sits in an HTML comment. A schedule is not a release.
    empsit = read_archive(
        '<ul><!--  <li><a href="/news.release/archives/empsit_11062026.htm">October 2026 Employment '
        'Situation</a> (<a aria-label="October 2026 Employment Situation PDF" href="/news.release/'
        'archives/empsit_11062026.pdf">PDF</a>)</li>  -->\n<li><a href="/news.release/archives/'
        'empsit_10022026.htm">September 2026 Employment Situation</a> (<a aria-label="September '
        '2026 Employment Situation PDF" href="/news.release/archives/empsit_10022026.pdf">PDF</a>)'
        '</li>\n<li>October 2025 Employment Situation &ndash; Not published because of 2025 lapse '
        'in federal government appropriations</li>', "empsit", "copy")
    assert empsit.first_release == {"2026-09": date(2026, 10, 2)}
    assert list(empsit.not_published) == ["2025-10"]


def _book(header: list[str], rows: list[list[Any]]) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


# Cells of routputMvQd.xlsx (downloaded 2026-11-13), vintages ROUTPUT19M1..19M3.
ROUTPUT_2019 = (["DATE", "ROUTPUT19M1", "ROUTPUT19M2", "ROUTPUT19M3"],
                [["2018:Q2", 18511.6, 18511.6, 18511.6], ["2018:Q3", 18665.0, 18665.0, 18665.0],
                 ["2018:Q4", "#N/A", 18784.6, 18784.6], ["2019:Q1", "#N/A", "#N/A", "#N/A"]])
# The embargo line of BEA's release page (in BEA_LATE), as the page prints it.
BEA_PAGE = (b'<div class="field field--name-field-release-date field--type-string field--label-hidden '
            b'field--item">EMBARGOED UNTIL RELEASE AT 8:30 A.M. EST, Thursday, February 28, 2019</div>')


@pytest.mark.parametrize("page", [True, False], ids=["bea-page", "no-bea-page"])
def test_gdp_vintage_held_for_a_late_bea_release_opens_at_that_release(tmp_path: Path,
                                                                         page: bool) -> None:
    """Regression: ROUTPUT19M2 prints 2018:Q4, which BEA released on 2019-02-28 after the
    shutdown; the end-of-the-15th rule opened it 12 days early (2019-02-16T04:59:59.999999Z)."""
    record_capture(tmp_path, "routputMvQd.xlsx", XLSX + "routputMvQd.xlsx", _book(*ROUTPUT_2019),
                   captured_at=CAPTURED)
    if page:
        record_capture(tmp_path, bea_file(BEA_LATE["2019-02"]), BEA_LATE["2019-02"], BEA_PAGE,
                       captured_at=CAPTURED)
    run = RtdsmAdapter(tmp_path, {"variables": ["ROUTPUT"], "first_vintage": "2019-01",
                                  "last_vintage": "2019-03"}).run(run_id="test")
    records = _by_id(run)
    # Other vintages open at the end of their 15th, New York.
    assert records["rtdsm:ROUTPUT:2018:Q3:ROUTPUT19M1"].available_at == \
        datetime(2019, 1, 16, 4, 59, 59, 999999, tzinfo=UTC)
    if page:
        q4 = records["rtdsm:ROUTPUT:2018:Q4:ROUTPUT19M2"]
        assert q4.available_at == datetime(2019, 2, 28, 13, 30, tzinfo=UTC)
        assert q4.payload["change"] == 2.5878           # BEA's "initial" 2.6% annual rate
        assert q4.availability.precision == "exact" and run.gaps == ()
        assert not [r for r in records if r.endswith("ROUTPUT19M3")]
    else:
        # Without the page the vintage is a Gap; 2018:Q4 opens with 19M3, late but never early.
        assert [(g.reason, g.vintage_range) for g in run.gaps] == \
            [("capture_unavailable", ("ROUTPUT19M2", "ROUTPUT19M2"))]
        assert records["rtdsm:ROUTPUT:2018:Q4:ROUTPUT19M3"].available_at == \
            datetime(2019, 3, 16, 3, 59, 59, 999999, tzinfo=UTC)


def test_real_gdp_unit_names_only_the_base_year_of_its_own_vintage(tmp_path: Path) -> None:
    """Regression: every ROUTPUT Record carried one unit naming the 2018 and 2023 re-basings, so a
    2016 vintage told the agent of BEA's later comprehensive updates. Cells of routputMvQd.xlsx
    (downloaded 2026-11-13) on both sides of the 2018 re-basing."""
    record_capture(tmp_path, "routputMvQd.xlsx", XLSX + "routputMvQd.xlsx",
                   _book(["DATE", "ROUTPUT18M7", "ROUTPUT18M8"],
                         [["2017:Q4", 17286.5, 18223.8], ["2018:Q1", 17371.9, 18324.0],
                          ["2018:Q2", "#N/A", 18507.2]]), captured_at=CAPTURED)
    records = _by_id(RtdsmAdapter(tmp_path, {"variables": ["ROUTPUT"], "first_vintage": "2018-07",
                                             "last_vintage": "2018-08"}).run(run_id="test"))
    assert records["rtdsm:ROUTPUT:2018:Q1:ROUTPUT18M7"].payload["unit"] == \
        "billions of chained 2009 dollars, SAAR"
    assert records["rtdsm:ROUTPUT:2018:Q1:ROUTPUT18M8"].payload["unit"] == \
        "billions of chained 2012 dollars, SAAR"


def test_a_re_basing_re_issues_a_value_even_when_its_number_is_unchanged(tmp_path: Path) -> None:
    """The unit is part of what a vintage prints: a number that happened to stay the same across
    the 2018 re-basing is a new version in 2012 dollars (no real case: every level moved)."""
    record_capture(tmp_path, "routputMvQd.xlsx", XLSX + "routputMvQd.xlsx",
                   _book(["DATE", "ROUTPUT18M7", "ROUTPUT18M8"], [["2017:Q4", 17286.5, 17286.5]]),
                   captured_at=CAPTURED)
    records = _by_id(RtdsmAdapter(tmp_path, {"variables": ["ROUTPUT"], "first_vintage": "2018-07",
                                             "last_vintage": "2018-08"}).run(run_id="test"))
    again = records["rtdsm:ROUTPUT:2017:Q4:ROUTPUT18M8"].payload
    assert (again["unit"], again["flag"]) == ("billions of chained 2012 dollars, SAAR", None)


@pytest.mark.parametrize("window", [("2016-10", "2017-01"), ("2026-10", "2026-12")])
def test_gdp_vintage_months_outside_the_checked_range_are_refused(window: tuple[str, str]) -> None:
    """Regression: only 2016-11..2026-11 was compared with BEA's releases; a vintage held for a
    late release outside it (as February 2019 was) would open at its 15th, before the release."""
    first, last = window
    with pytest.raises(ValueError, match="compared with BEA's GDP release days"):
        RtdsmAdapter(SAMPLE, {"variables": ["PCPI", "NOUTPUT"], "first_vintage": first,
                              "last_vintage": last})


def test_a_bls_vintage_that_revises_without_a_new_month_is_a_gap(tmp_path: Path) -> None:
    """Regression: a vintage opens at the release of its newest month, so one that revised an
    older month without printing a newer one would open that revision too early. No real
    vintage of 2016-11..2026-08 does it: PCPI25M10's real cells, with 2025:08 changed in 25M11."""
    shutil.copytree(SAMPLE / "wayback", tmp_path / "wayback")
    record_capture(tmp_path, "pcpiMvMd.xlsx", XLSX + "pcpiMvMd.xlsx",
                   _book(["DATE", "PCPI25M10", "PCPI25M11"],
                         [["2025:07", 322.132, 322.132], ["2025:08", 323.364, 323.5],
                          ["2025:09", 324.368, 324.368], ["2025:10", "#N/A", "#N/A"]]),
                   captured_at=CAPTURED)
    selection = {"variables": ["PCPI"], "first_vintage": "2025-10", "last_vintage": "2025-11",
                 "bls_pages": json.loads((SAMPLE / "selection.json").read_text())["bls_pages"]}
    run = RtdsmAdapter(tmp_path, selection).run(run_id="test")
    assert [(g.reason, g.vintage_range) for g in run.gaps] == \
        [("revision_without_new_month:2025:09", ("PCPI25M11", "PCPI25M11"))]
    assert {r.vintage_key for r in run.records} == {"PCPI25M10"}


@pytest.mark.parametrize("first", ["2025-10", "2025-12"])
def test_a_revision_carried_through_a_gapped_vintage_still_waits_for_a_new_month(
        tmp_path: Path, first: str) -> None:
    """Regression: 25M11 revises 2025:08 without a new month (a Gap); 25M12 repeats 25M11 and
    still adds no month. Compared only with the column before, 25M12 passed and opened the
    revision at September's release (2025-10-24), before it existed. Both vintages wait, whether
    or not the selection starts before the revision."""
    shutil.copytree(SAMPLE / "wayback", tmp_path / "wayback")
    record_capture(tmp_path, "pcpiMvMd.xlsx", XLSX + "pcpiMvMd.xlsx",
                   _book(["DATE", "PCPI25M10", "PCPI25M11", "PCPI25M12"],
                         [["2025:07", 322.132, 322.132, 322.132],
                          ["2025:08", 323.364, 323.5, 323.5],
                          ["2025:09", 324.368, 324.368, 324.368],
                          ["2025:10", "#N/A", "#N/A", "#N/A"]]),
                   captured_at=CAPTURED)
    selection = {"variables": ["PCPI"], "first_vintage": first, "last_vintage": "2025-12",
                 "bls_pages": json.loads((SAMPLE / "selection.json").read_text())["bls_pages"]}
    run = RtdsmAdapter(tmp_path, selection).run(run_id="test")
    assert not [r.record_id for r in run.records if r.payload["value"] == 323.5]
    assert [g.vintage_range[0] for g in run.gaps
            if g.reason == "revision_without_new_month:2025:09"] == \
        [label for label in ("PCPI25M11", "PCPI25M12") if vintage_month(label, "PCPI") >= first]


def test_a_matrix_that_does_not_read_fails_loud(tmp_path: Path) -> None:
    """An unexpected cell raises instead of becoming a Gap after part of the variable shipped."""
    header, rows = ROUTPUT_2019
    record_capture(tmp_path, "routputMvQd.xlsx", XLSX + "routputMvQd.xlsx",
                   _book(header, [*rows[:3], ["2018:Q4", "#N/A", "n.a.", 18784.6]]),
                   captured_at=CAPTURED)
    with pytest.raises(ValueError, match="unexpected cell 'n.a.'"):
        RtdsmAdapter(tmp_path, {"variables": ["ROUTPUT"], "first_vintage": "2019-01",
                                "last_vintage": "2019-03"}).run(run_id="test")


def test_vintage_years_expand_and_unknown_labels_fail_closed() -> None:
    assert vintage_month("PCPI98M11", "PCPI") == "1998-11"
    assert vintage_month("PCPI25M2", "PCPI") == "2025-02"
    assert vintage_month("RUC26Q1", "RUC") == "2026-02"
    assert vintage_month("ROUTPUT65M11", "ROUTPUT") == "1965-11"
    with pytest.raises(ValueError):
        vintage_month("PCPIX25M12", "PCPI")


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample, copied under ``raw_root``; its selection."""
    shutil.copytree(SAMPLE, raw_root)
    return json.loads((raw_root / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    return list(_sample_run().records)
