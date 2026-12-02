"""Advance Monthly Retail reports, from the real sample and captures made from it.

The sample (``samples/census-eits``) holds the listing and release-day table as served on
2026-12-02 and the reports of March 2020 (released 2020-04-15) and April 2020 (2020-05-15, the
COVID drop), each PDF with its spreadsheet twin. It was captured without release-day copies.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.census_eits import adapter as module
from worldreset.adapters.census_eits import title
from worldreset.adapters.census_eits.acquire import links, twins
from worldreset.adapters.census_eits.adapter import CensusEitsAdapter
from worldreset.adapters.census_eits.report import Pdf, clean_label, read_pdf, split
from worldreset.adapters.wayback import copy_url
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "census-eits"
CAPTURED = datetime(2026, 12, 2, tzinfo=UTC)
CURRENT = "https://www.census.gov/retail/marts/www/marts_current.pdf"
COPY_STAMP = "20200515123500"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample's files and selection, copied under ``raw_root``."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return CensusEitsAdapter(raw_root, selection).run(run_id="test")


def sample_records(tmp_path: Path) -> list[Record]:
    return list(_run(tmp_path, write_sample(tmp_path)).records)


def _one(run: AdapterRun, key: str, vintage: str) -> Record:
    found = [r for r in run.records if r.logical_key == key and r.vintage_key == vintage]
    assert len(found) == 1, (key, vintage, len(found))
    return found[0]


def test_each_report_opens_at_8_30_new_york_on_its_release_day(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    assert not run.gaps
    # 37 lines x 10 month columns, for each of the two reports.
    assert len(run.records) == 740
    april = _one(run, "retail-food-services-total:2020-04:sa", "2020-04")
    assert april.available_at == datetime(2020, 5, 15, 12, 30, tzinfo=UTC)       # 8:30 EDT
    assert (april.availability.precision, april.availability.basis) == ("exact", "source_declared_time")
    assert april.payload["sales"] == 403946.0 and april.payload["estimate"] == "advance"
    # Table 2: -16.4% from March, -21.6% from April 2019, as page 1 prints.
    assert (april.payload["pct_change_prior_month"], april.payload["pct_change_year_ago"]) == (-16.4, -21.6)
    march = _one(run, "retail-food-services-total:2020-03:sa", "2020-03")
    assert march.available_at == datetime(2020, 4, 15, 12, 30, tzinfo=UTC)
    assert (march.payload["sales"], march.payload["estimate"]) == (483066.0, "advance")


def test_a_later_report_reprints_a_month_as_a_new_version(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    advance = _one(run, "retail-food-services-total:2020-03:sa", "2020-03")
    revised = _one(run, "retail-food-services-total:2020-03:sa", "2020-04")
    # March 2020 adjusted: 483,066 advance, then 483,476 preliminary in the April report, whose
    # Table 2 gives March's -8.3% from February (page 1: "revised from down 8.4 percent").
    assert (revised.payload["sales"], revised.payload["estimate"]) == (483476.0, "preliminary")
    assert revised.payload["pct_change_prior_month"] == -8.3
    assert revised.available_at > advance.available_at
    assert advance.payload["pct_change_prior_month"] == -8.7


def test_marks_and_not_adjusted_totals_to_date(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    new_cars = _one(run, "44111:2020-04:sa", "2020-04")
    assert (new_cars.payload["sales"], new_cars.payload["mark"]) == (None, "(NA)")
    unadjusted = _one(run, "retail-food-services-total:2020-04:nsa", "2020-04")
    assert (unadjusted.payload["sales"], unadjusted.payload["months_to_date"],
            unadjusted.payload["sales_to_date"], unadjusted.payload["pct_change_to_date_year_ago"]) == \
        (401451.0, 4, 1844720.0, -4.3)
    year_ago = _one(run, "retail-food-services-total:2019-04:nsa", "2020-04")
    assert year_ago.payload["estimate"] is None and year_ago.payload["sales"] == 509413.0
    gafo = _one(run, "gafo:2020-03:sa", "2020-04")
    assert gafo.payload["line"] == "GAFO" and gafo.payload["naics_code"] is None
    assert title(april := _one(run, "4451:2020-04:sa", "2020-04")) == \
        "Retail sales, Grocery stores (4451), 2020-04, seasonally adjusted, report 2020-04"
    assert april.payload["line"] == "Grocery stores"


def test_labels_lose_leaders_and_footnote_marks() -> None:
    assert clean_label("GAFO4………………………....……...") == "GAFO"
    assert clean_label("       Auto & other motor veh. dealers .") == "Auto & other motor veh. dealers"
    assert clean_label("       Department stores (incl. L.D.)5……") == "Department stores (incl. L.D.)"
    assert clean_label("Other general merch. stores…. ..………..") == "Other general merch. stores"


def test_listing_links_choose_the_twin_by_its_period() -> None:
    base = "https://www2.census.gov/retail/releases/historical/marts/"
    listing = "".join(f'<a href="{base}{name}">x</a>' for name in
                      ("adv2205.pdf", "rs2205.xlsx", "adv2206.pdf", "rs2206.xlsx"))
    # The folder's index links by name: it also has rs2205.xls, which the listing does not link.
    folder = "".join(f'<a href="{name}">{name}</a>' for name in ("rs2205.xls", "rs2205.xlsx"))
    found = twins(links(listing), links(folder))
    assert found["2022-05"]["twin"].endswith("rs2205.xls")
    assert found["2022-06"]["twin"].endswith("rs2206.xlsx")
    assert found["2022-05"]["pdf"] == base + "adv2205.pdf"


def test_numbers_pypdf_runs_together_are_compared_without_spaces() -> None:
    # 2020-09 Table 1, as pypdf reads it: "4,214,16 9" and "85,77684,40675,98687,792".
    assert split("4,214,1690.6494,796508,749513,906454,138500,204513,347503,591500,837479,896482,886",
                 12) == [["4,214,169", "0.6", "494,796", "508,749", "513,906", "454,138", "500,204",
                          "513,347", "503,591", "500,837", "479,896", "482,886"]]
    # Small whole numbers run together read more than one way: such a copy row is not read.
    assert len(split("(*)(*)(*)26652773764(*)282644675667", 12)) == 2


# Captures made from the sample ------------------------------------------------------------

def _copy(raw_root: Path, selection: dict[str, Any], body: bytes) -> str:
    """Save ``body`` as a release-day Wayback copy of marts_current.pdf for the April report."""
    filename = f"wayback/{COPY_STAMP}/marts_current-20200515.pdf"
    url = copy_url(COPY_STAMP, CURRENT)
    record_capture(raw_root, filename, url, body, captured_at=CAPTURED,
                   content_type="application/pdf", final_url=url)
    record_capture(raw_root, f"{filename}.headers.json", url, b"{}", captured_at=CAPTURED,
                   content_type="application/json", final_url=url)
    selection["reports"]["2020-04"]["copy"] = filename
    return filename


def _archive_listing(raw_root: Path, selection: dict[str, Any], stamp: str) -> None:
    name = "wayback-listings/adv2004.pdf.json"
    rows = [["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"],
            ["gov,census)/adv2004.pdf", stamp, "https://www2.census.gov/x/adv2004.pdf",
             "application/pdf", "200", "ABC", "1"]]
    record_capture(raw_root, name, "https://web.archive.org/cdx/search/cdx?url=adv2004.pdf",
                   json.dumps(rows).encode(), captured_at=CAPTURED, content_type="application/json")
    selection["reports"]["2020-04"]["archive_listing"] = name


def _april_copy_prints(monkeypatch: pytest.MonkeyPatch, total: str) -> None:
    """Make the copy (and only it) print ``total`` as the April adjusted total."""
    archive = (SAMPLE / "reports" / "adv2004.pdf").read_bytes()

    def read(body: bytes) -> Pdf:
        pdf = read_pdf(archive if body == b"COPY" else body)
        if body != b"COPY":
            return pdf
        assert "403,946" in pdf.table1[0]
        return dataclasses.replace(pdf, table1=[pdf.table1[0].replace("403,946", total),
                                                *pdf.table1[1:]])

    monkeypatch.setattr(module, "read_pdf", read)


def test_a_copy_with_the_archive_numbers_leaves_the_archive_as_first_print(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    selection = write_sample(tmp_path)
    _copy(tmp_path, selection, b"COPY")
    _april_copy_prints(monkeypatch, "403,946")
    run = _run(tmp_path, selection)
    assert not run.gaps and len(run.records) == 740
    april = _one(run, "retail-food-services-total:2020-04:sa", "2020-04")
    assert april.provenance["url"].startswith("https://www2.census.gov/")


def test_a_copy_that_differs_is_the_first_print_and_the_archive_a_later_version(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    selection = write_sample(tmp_path)
    _copy(tmp_path, selection, b"COPY")
    _archive_listing(tmp_path, selection, "20201101101500")
    _april_copy_prints(monkeypatch, "403,900")
    run = _run(tmp_path, selection)
    assert not run.gaps
    first = _one(run, "retail-food-services-total:2020-04:sa", "2020-04")
    assert first.payload["sales"] == 403900.0 and first.payload["print"] == "first_print"
    assert first.available_at == datetime(2020, 5, 15, 12, 30, tzinfo=UTC)
    assert "web.archive.org" in first.provenance["url"]
    later = _one(run, "retail-food-services-total:2020-04:sa", "2020-04:archive_revised")
    assert later.payload["sales"] == 403946.0
    assert later.available_at == datetime(2020, 11, 1, 10, 15, tzinfo=UTC)
    assert later.availability.basis == "exact_payload_capture"
    assert len(run.records) == 740 + 370


def test_a_differing_copy_without_the_archive_listing_is_a_gap_for_the_archive_numbers(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    selection = write_sample(tmp_path)
    _copy(tmp_path, selection, b"COPY")
    _april_copy_prints(monkeypatch, "403,900")
    run = _run(tmp_path, selection)
    assert [gap.reason for gap in run.gaps] == ["archive_version:no_first_capture"]
    assert len(run.records) == 740


def test_a_copy_of_another_report_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    _copy(tmp_path, selection, (SAMPLE / "reports" / "adv2003.pdf").read_bytes())
    run = _run(tmp_path, selection)
    assert [gap.reason for gap in run.gaps] == ["release_day_copy_not_of_this_report"]
    assert {r.vintage_key for r in run.records} == {"2020-03"}


def test_a_twin_that_disagrees_with_its_pdf_fails_closed(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["reports"]["2020-04"]["twin"] = selection["reports"]["2020-03"]["twin"]
    run = _run(tmp_path, selection)
    assert len(run.gaps) == 1 and run.gaps[0].reason.startswith("report_unreadable:ValueError")
    assert {r.vintage_key for r in run.records} == {"2020-03"}


def test_a_release_day_off_the_schedule_fails_closed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    selection = write_sample(tmp_path)

    def read(body: bytes) -> Pdf:
        pdf = read_pdf(body)
        return dataclasses.replace(pdf, release_day=pdf.release_day.replace(day=14)) \
            if pdf.report == "2020-04" else pdf

    monkeypatch.setattr(module, "read_pdf", read)
    run = _run(tmp_path, selection)
    assert [gap.reason for gap in run.gaps] == \
        ["report_not_confirmed:release_day:2020-05-14!=schedule:2020-05-15"]


def test_missing_captures_are_gaps(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    (tmp_path / selection["reports"]["2020-03"]["pdf"]).unlink()
    del selection["reports"]["2020-04"]
    run = _run(tmp_path, selection)
    assert sorted(gap.reason.split(":")[0] for gap in run.gaps) == \
        ["report_not_captured", "report_unreadable"]
    assert not run.records
    # Without the release-day table nothing is emitted.
    (tmp_path / selection["release_dates"]).unlink()
    run = _run(tmp_path, selection)
    assert not run.records and run.gaps[0].reason.startswith("release_dates_unavailable")
