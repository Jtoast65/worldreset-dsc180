"""BLS JOLTS news releases: first prints, reissues and Gaps, from the real sample and pages made
from it.

The sample (``samples/bls-labour-programs-jolts``) holds two archive pages as bls.gov served them
on 2026-12-01: the release of 2020-06-09 (Last Modified Date June 24, 2020, no reissue note, and
no release-day copy sought: its first print is a Gap) and the December 2025 release, moved by the
2026 lapse to Thursday 2026-02-05 (14 tables, last modified that day: its first print).
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.bls_labour_programs_jolts import title
from worldreset.adapters.bls_labour_programs_jolts.adapter import BlsLabourProgramsJoltsAdapter
from worldreset.adapters.bls_labour_programs_jolts.tables import period
from worldreset.adapters.capture import record_capture
from worldreset.adapters.wayback import copy_url
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "bls-labour-programs-jolts"
PAGE_2026 = SAMPLE / "archives" / "jolts_02052026.htm"
CAPTURED = datetime(2026, 12, 1, tzinfo=UTC)
CURRENT = "https://www.bls.gov/news.release/jolts.nr0.htm"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample's pages and selection, copied under ``raw_root``."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return BlsLabourProgramsJoltsAdapter(raw_root, selection).run(run_id="test")


def _page(**changes: str) -> bytes:
    """The 2026-02-05 page with some strings replaced."""
    text = PAGE_2026.read_bytes().decode("cp1252", errors="replace")
    for old, new in changes.items():
        assert old in text, old
        text = text.replace(old, new)
    return text.encode("utf-8")


def _archive(raw_root: Path, body: bytes, name: str = "jolts_02052026.htm") -> str:
    filename = f"archives/{name}"
    record_capture(raw_root, filename, f"https://www.bls.gov/news.release/archives/{name}", body,
                   captured_at=CAPTURED, content_type="text/html")
    return filename


def _copy(raw_root: Path, body: bytes, stamp: str) -> str:
    filename = f"wayback/{stamp}/jolts.nr0.htm"
    url = copy_url(stamp, CURRENT)
    record_capture(raw_root, filename, url, body, captured_at=CAPTURED, content_type="text/html",
                   final_url=url)
    record_capture(raw_root, f"{filename}.headers.json", url, b"{}", captured_at=CAPTURED,
                   content_type="application/json", final_url=url)
    return filename


def _selection(archive: str, copy: str | None = None, day: str = "2026-02-05") -> dict[str, Any]:
    return {"start_day": day, "end_day": day, "days": [day],
            "releases": [{"release_day": day, "archive": archive, "copy": copy}]}


REISSUED = {"Last Modified Date:</strong> February 05, 2026":
            "Last Modified Date:</strong> February 06, 2026",
            "Media contact:": "(NOTE: This news release was reissued on February 6, 2026, "
                              "correcting table 1.)\nMedia contact:"}


def test_the_sample_opens_at_10_eastern_or_at_the_end_of_its_last_modified_day(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    opens = {(r.payload["release_day"], r.payload["print"], r.available_at) for r in run.records}
    assert opens == {
        # 10:00 a.m. EST, the release day the page prints and its Last Modified Date.
        ("2026-02-05", "first_print", datetime(2026, 2, 5, 15, 0, tzinfo=UTC)),
        # Last modified 2020-06-24 with no reissue note, and no release-day copy: the first print
        # is a Gap, and today's page opens at the end of 2020-06-24 in New York (EDT).
        ("2020-06-09", "reissue_2020-06-24",
         datetime(2020, 6, 25, 3, 59, 59, 999999, tzinfo=UTC)),
    }
    assert [(g.locator, g.reason) for g in run.gaps] == [
        ("archives/jolts_06092020.htm",
         "first_print:last_modified_after_release_day_and_no_release_day_copy")]


def test_every_cell_of_the_14_tables_is_a_row(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    rows = [r for r in run.records if r.payload_kind == "release_table"
            and r.payload["release_day"] == "2026-02-05"]
    # Tables 1-6 and 8-13: 32 rows x 5 months x level and rate (SA) or 2 months (NSA); tables 7
    # and 14: 42 size-class rows. "Change from" columns are not read.
    assert len(rows) == 3744
    assert {r.payload["table"] for r in rows} == set(range(1, 15))
    by_key = {r.logical_key: r for r in rows}
    total = by_key["job openings|industry|total private|level|seasonally adjusted:2025-12"]
    assert total.payload | {"url": None} == {
        "release_day": "2026-02-05", "print": "first_print",
        "series": "job openings|industry|total private|level|seasonally adjusted",
        "series_title": "JOLTS job openings level, Total private, seasonally adjusted",
        "measure": "Job openings", "row": "Total private", "kind": "level",
        "seasonal_adjustment": "seasonally adjusted", "unit": "thousands", "period": "2025-12",
        "preliminary": True, "table": 1, "value": 5804.0, "printed": "5,804", "url": None}
    size = by_key["quits|quits|establishment size 5,000 or more employees|rate|not seasonally adjusted:2025-12"]
    assert (size.payload["series_title"], size.payload["printed"]) == (
        "JOLTS quits rate, establishment size 5,000 or more employees, not seasonally adjusted",
        "0.7")
    # Total nonfarm openings: the headline 6.5 million of the text.
    assert by_key["job openings|total|level|seasonally adjusted:2025-12"].payload["value"] == 6542.0
    assert not by_key["job openings|total|level|seasonally adjusted:2024-12"].payload["preliminary"]
    assert title(total) == ("JOLTS job openings level, Total private, seasonally adjusted, "
                            "2025-12: 5,804 (preliminary) (release 2026-02-05, first print)")


def test_the_release_text_keeps_no_contact_lines(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    release = next(r for r in run.records if r.payload_kind == "release"
                   and r.payload["release_day"] == "2026-02-05")
    assert release.payload["title"] == "Job Openings and Labor Turnover, December 2025"
    text = release.payload["text"]
    assert text.startswith("For release 10:00 a.m. (ET) Thursday, February 5, 2026")
    assert "job openings continued to trend down to 6.5 million" in text
    assert "@" not in text and "(202)" not in text


def test_a_reissue_after_a_release_day_copy_is_a_second_print(tmp_path: Path) -> None:
    archive = _archive(tmp_path, _page(**REISSUED, **{
        '<span class="datavalue">5,804</span>': '<span class="datavalue">5,805</span>'}))
    # 15:20 UTC on 2026-02-05 is 10:20 EST: after the release, on the release day.
    copy = _copy(tmp_path, _page(), "20260205152000")
    run = _run(tmp_path, _selection(archive, copy))
    assert run.gaps == ()
    versions = [r for r in run.records if r.logical_key ==
                "job openings|industry|total private|level|seasonally adjusted:2025-12"]
    assert [(r.vintage_key, r.available_at, r.payload["printed"]) for r in versions] == [
        ("2026-02-05:first_print", datetime(2026, 2, 5, 15, 0, tzinfo=UTC), "5,804"),
        ("2026-02-05:reissue_2026-02-06", datetime(2026, 2, 7, 4, 59, 59, 999999, tzinfo=UTC),
         "5,805")]
    assert versions[0].provenance["url"] == copy_url("20260205152000", CURRENT)
    reissue = next(r for r in run.records if r.payload_kind == "release"
                   and r.payload["print"] == "reissue_2026-02-06")
    assert reissue.payload["reissue_note"] == ("NOTE: This news release was reissued on February "
                                               "6, 2026, correcting table 1.")


def test_a_copy_equal_to_the_archive_page_is_one_print(tmp_path: Path) -> None:
    archive = _archive(tmp_path, _page(**REISSUED))
    copy = _copy(tmp_path, _page(), "20260205152000")
    run = _run(tmp_path, _selection(archive, copy))
    # The note is part of the release text, so the reissued page says something the copy does
    # not: two prints even with the same values.
    prints = {r.payload["print"] for r in run.records if r.payload_kind == "release"}
    assert prints == {"first_print", "reissue_2026-02-06"}
    same = _archive(tmp_path, _page(**{"Last Modified Date:</strong> February 05, 2026":
                                       "Last Modified Date:</strong> February 09, 2026"}),
                    name="jolts_02052026-b.htm")
    run = _run(tmp_path, _selection(same, copy))
    assert {r.payload["print"] for r in run.records} == {"first_print"}
    assert run.gaps == ()


@pytest.mark.parametrize(("stamp", "body", "reason"), [
    # 14:40 UTC is 09:40 EST, before the release: the copy shows the January release.
    ("20260205144000", None, "first_print:release_day_copy_not_of_this_release"),
    # The next day's copy is not a release-day copy.
    ("20260206152000", None, "first_print:release_day_copy_not_of_this_release"),
    # A copy on the release day that still prints the previous release.
    ("20260205160000", {"Thursday, February 5, 2026": "Wednesday, January 7, 2026"},
     "first_print:release_day_copy_not_of_this_release"),
])
def test_a_copy_not_of_the_release_day_leaves_the_first_print_a_gap(
        tmp_path: Path, stamp: str, body: dict[str, str] | None, reason: str) -> None:
    archive = _archive(tmp_path, _page(**REISSUED))
    copy = _copy(tmp_path, _page(**(body or {})), stamp)
    run = _run(tmp_path, _selection(archive, copy))
    assert [g.reason for g in run.gaps] == [reason]
    assert {r.payload["print"] for r in run.records} == {"reissue_2026-02-06"}
    assert {r.available_at for r in run.records} == {datetime(2026, 2, 7, 4, 59, 59, 999999,
                                                              tzinfo=UTC)}


def test_a_reissue_note_without_a_copy_opens_at_the_end_of_its_day(tmp_path: Path) -> None:
    run = _run(tmp_path, _selection(_archive(tmp_path, _page(**REISSUED))))
    assert [g.reason for g in run.gaps] == ["first_print:reissued_and_no_release_day_copy"]
    assert {r.vintage_key for r in run.records if r.payload_kind == "release"} == {
        "reissue_2026-02-06"}


def test_the_cancelled_september_2025_release_is_one_record(tmp_path: Path) -> None:
    body = _page(**{
        "Thursday, February 5, 2026": "Tuesday, December 9, 2025",
        "Last Modified Date:</strong> February 05, 2026": "Last Modified Date:</strong> December 09, 2025",
        "Media contact:": "|Publication of the September 2025 JOLTS news release was canceled due "
                          "to a lapse in appropriations.  |\nMedia contact:"})
    archive = _archive(tmp_path, body, name="jolts_12092025.htm")
    run = _run(tmp_path, _selection(archive, day="2025-12-09"))
    assert run.gaps == ()
    cancelled = [r for r in run.records if r.payload_kind == "not_published"]
    assert [(r.logical_key, r.available_at, r.payload["release_day"]) for r in cancelled] == [
        ("not_published:2025-09", datetime(2025, 12, 9, 15, 0, tzinfo=UTC), "2025-11-04")]
    assert title(cancelled[0]) == ("Job Openings and Labor Turnover, 2025-09: not published "
                                   "(release 2025-11-04, first print)")


def test_a_release_that_does_not_say_so_fails_closed(tmp_path: Path) -> None:
    body = _page(**{"Thursday, February 5, 2026": "Tuesday, December 9, 2025",
                    "Last Modified Date:</strong> February 05, 2026":
                    "Last Modified Date:</strong> December 09, 2025"})
    run = _run(tmp_path, _selection(_archive(tmp_path, body, name="jolts_12092025.htm"),
                                    day="2025-12-09"))
    assert run.records == ()
    assert [g.reason.split(":")[0] for g in run.gaps] == ["print_not_recognised"]


def test_a_page_of_another_release_day_is_a_gap(tmp_path: Path) -> None:
    run = _run(tmp_path, _selection(_archive(tmp_path, _page()), day="2026-02-04"))
    assert run.records == ()
    assert run.gaps[0].reason.startswith("release_not_recognised:the archive page prints")


@pytest.mark.parametrize(("header", "expected"), [
    ("Dec. 2024", "2024-12"), ("Sept. 2025", "2025-09"), ("June 2020", "2020-06"),
    ("May 2020", "2020-05"), ("2016", "2016"), ("Change from: Nov. 2025 - Dec. 2025", None)])
def test_column_periods(header: str, expected: str | None) -> None:
    assert period(header) == expected


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample (a release and its table rows), and the
    not_published Record of a page made from it."""
    records = list(_run(tmp_path, write_sample(tmp_path)).records)
    body = _page(**{
        "Thursday, February 5, 2026": "Tuesday, December 9, 2025",
        "Last Modified Date:</strong> February 05, 2026": "Last Modified Date:</strong> December 09, 2025",
        "Media contact:": "Publication of the September 2025 JOLTS news release was canceled due "
                          "to a lapse in appropriations.\nMedia contact:"})
    extra = tmp_path / "cancelled"
    run = _run(extra, _selection(_archive(extra, body, name="jolts_12092025.htm"), day="2025-12-09"))
    return records + [r for r in run.records if r.payload_kind == "not_published"]
