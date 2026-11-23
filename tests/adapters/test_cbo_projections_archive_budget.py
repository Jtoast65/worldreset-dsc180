"""CBO budget projections archive on its real sample (samples/cbo-projections-archive-budget/):
51118-2020-03, 51118-2021-02 (a note restoring Table 1-6 on 2021-03-11) and both copies of
51118-2023-05 (a note of 2023-10-16 correcting Supplemental Table 2). Values checked by eye
against the workbooks and the table images they carry."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.cbo_projections_archive_budget.adapter import (
    CboProjectionsArchiveBudgetAdapter,
)
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "cbo-projections-archive-budget"
REPORT_2021_02 = datetime(2021, 2, 12, 4, 59, 59, 999999, tzinfo=UTC)     # end of 2021-02-11, New York
NOTE_2021_03_11 = datetime(2021, 3, 12, 4, 59, 59, 999999, tzinfo=UTC)
REPORT_2023_05 = datetime(2023, 5, 13, 3, 59, 59, 999999, tzinfo=UTC)
NOTE_2023_10_16 = datetime(2023, 10, 17, 3, 59, 59, 999999, tzinfo=UTC)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample; its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the real sample."""
    return list(_run().records)


def _value_records() -> list[Record]:
    """The sample's value Records (no tombstones)."""
    return [r for r in _run().records if r.payload_kind != "tombstone"]


@cache
def _run() -> AdapterRun:
    return CboProjectionsArchiveBudgetAdapter(SAMPLE, json.loads((SAMPLE / "selection.json").read_text())).run(run_id="test")


def _values(vintage: str, table: str, line: str, unit: str, period: str, section: str | None = None) -> list[Record]:
    return sorted((r for r in _value_records()
                   if (r.payload["vintage"], r.payload["table"], r.payload["line"], r.payload["unit"], r.payload["period"])
                   == (vintage, table, line, unit, period) and section in (None, r.payload["section"])),
                  key=lambda r: r.available_at)


def _visible(records: list[Record], as_of: datetime) -> list[float]:
    """The latest version visible at ``as_of``, as a search shows it."""
    return [r.payload["value"] for r in records if r.available_at <= as_of][-1:]


def test_the_baseline_table_by_its_real_layout() -> None:
    """Review findings 2 and 3: the unit line sits under the row of years and sections nest by
    column or indent, so Table 1-1 (deficit, debt) failed in every file or collided on its
    keys. 51118-2021-02's Table 1-1 as printed (and as the table image in the file shows it)."""
    taxes = _values("2021-02", "1-1", "Individual income taxes", "billions of dollars", "2020", "Revenues")[0]
    assert (taxes.payload["value"], taxes.payload["column"], taxes.payload["kind"]) == (1608.662, "Actual, 2020", "actual")
    total = _values("2021-02", "1-1", "Individual income taxes", "billions of dollars", "2022-2026", "Revenues")[0]
    assert (total.payload["value"], total.payload["column"], total.payload["kind"], total.payload["fiscal_year"]) == (
        10969.816, "Total 2022–2026", "projected", None)
    assert _values("2021-02", "1-1", "Deficit (-) or Surplus", "billions of dollars", "2020")[0].payload["value"] == -3131.917
    assert _values("2021-02", "1-1", "Debt Held by the Public", "billions of dollars", "2031")[0].payload["value"] == 35303.844
    # "Off-budget" (its footnote letter dropped) under three different lines, in both units.
    assert {r.payload["section"]: r.payload["value"] for r in _values("2021-02", "1-1", "Off-budget", "percentage of GDP", "2020")} == {
        "Revenues / Total": 4.597, "Outlays / Total": 4.551, "Deficit (-) or Surplus": 0.046}


CAPS_2020_03 = ("Caps on Budget Authority Specified in the Budget Control Act (as Amended), Including "
                "Automatic Reductions to the Caps")


@pytest.mark.parametrize(("vintage", "table", "line", "sections"), [
    # A total after a closing subtotal and a blank row sums the outer group, not the last one;
    # one after a block of a single line ("Debt service", a blank row) still sums its own.
    ("2021-02", "1-6", "Total Change in Outlays", {"Legislative Changes / Changes in Outlays",
                                                   "Economic Changes / Change in Outlays",
                                                   "Technical Changes / Changes in Outlays"}),
    ("2023-05", "supplemental 2", "Total Mandatory Outlays, Net of Offsetting Receipts", {""}),
    # "Subtotal, nondefense" right above it closed Nondefense.
    ("2023-05", "supplemental 1", "Total Outlays", {"Outlays"}),
    # A heading wrapped after "Including" is one heading, not a heading and a subheading.
    ("2020-03", "5", "Defense", {"Budget Authority", "Outlays", "Adjustments to the Caps", CAPS_2020_03}),
])
def test_sections_follow_the_printed_nesting(vintage: str, table: str, line: str, sections: set[str]) -> None:
    """Wrong-label regression: totals sit deeper than the lines they sum (columns D and E in
    2017-2018, an indent later), so depth alone filed "Total Change in Outlays" under "Net
    interest" and "Total Outlays" under "Nondefense"; a heading wrapped over three rows became
    a heading and a subheading."""
    assert {r.payload["section"] for r in _value_records()
            if (r.payload["vintage"], r.payload["table"], r.payload["line"]) == (vintage, table, line)} == sections


def test_each_sheet_is_its_own_table() -> None:
    """Review findings 5 and 7: "Table 1-1, adjusted" overwrote "Table 1-1", and sheets named
    "Table 1" ... "Table 5" (51118-2020-03, -2023-05) gave nothing."""
    tables = {(r.payload["vintage"], r.payload["table"]) for r in _value_records()}
    assert {("2021-02", "1-1"), ("2021-02", "1-1 adjusted"), ("2020-03", "4"), ("2020-03", "4 adjusted"),
            ("2023-05", "1"), ("2023-05", "5"), ("2023-05", "supplemental 4")} <= tables
    deficit = _values("2023-05", "1", "Deficit", "billions of dollars", "2022")[0]
    assert (deficit.payload["value"], deficit.payload["kind"]) == (-1375.925, "actual")


def test_a_note_naming_a_table_opens_that_table_at_its_day() -> None:
    """Leak contract (review finding 1's class): "On March 11, 2021, CBO reposted this file to
    restore data that were missing from Table 1-6." Table 1-6 opens at the end of that day, the
    rest of the file at the end of the report day; the file's Last-Modified, 2021-03-11 21:50:58
    UTC, is that note's re-upload and moves nothing else."""
    opens = {(r.payload["table"], r.available_at) for r in _value_records() if r.payload["vintage"] == "2021-02"}
    assert {at for table, at in opens if table == "1-6"} == {NOTE_2021_03_11}
    assert {at for table, at in opens if table != "1-6"} == {REPORT_2021_02}
    gap = next(g for g in _run().gaps if g.reason == "values_before_correction_not_archived:2021-02:1-6")
    assert gap.time_range == (REPORT_2021_02.isoformat(), NOTE_2021_03_11.isoformat())


def test_a_later_copy_is_a_version_at_its_note_day() -> None:
    """The copy of 2023-11-16 says "On October 16, 2023, CBO reposted this file to correct the
    names of two funds listed in Supplemental Table 2": the line called Coronavirus Relief Fund
    printed 17.598 for 2023 and prints 6.0; the reposted value opens at the end of 2023-10-16."""
    versions = _values("2023-05", "supplemental 2", "Coronavirus Relief Fund", "billions of dollars", "2023")
    assert [(r.payload["value"], r.available_at, r.payload["posted"]) for r in versions] == [
        (17.598, REPORT_2023_05, "2023-05-12"), (6.0, NOTE_2023_10_16, "2023-10-16")]
    assert versions[0].logical_key == versions[1].logical_key
    # The later version orders after the earlier, so a search shows only it from its opening on.
    assert [r.native_order for r in versions] == ["2023-05-12", "2023-10-16"]
    assert _visible(versions, datetime(2023, 10, 16, 12, tzinfo=UTC)) == [17.598]
    assert _visible(versions, NOTE_2023_10_16) == [6.0]


def _shown(as_of: datetime) -> dict[str, Record]:
    """What a search shows of each line at ``as_of``: its latest version by native order that is
    visible then, unless that is a tombstone."""
    latest: dict[str, Record] = {}
    for r in sorted(_run().records, key=lambda r: r.native_order):
        if r.available_at <= as_of:
            latest[r.logical_key] = r
    return {key: r for key, r in latest.items() if r.payload_kind != "tombstone"}


def test_a_line_a_repost_renames_is_retracted() -> None:
    """Wrong-value regression (adversarial review finding 1): the repost renames row 43 of
    Supplemental Table 2 from "Coronavirus State and Local Fiscal Recovery Funds", a name CBO's
    note says was wrong, to "Coronavirus Relief Fund". The old name kept its 2022 value 106.019
    beside the new one; from the repost's opening it is gone."""
    def lines(as_of: datetime) -> dict[str, float]:
        return {r.payload["line"]: r.payload["value"] for r in _shown(as_of).values()
                if (r.payload["vintage"], r.payload["table"], r.payload["period"]) == ("2023-05", "supplemental 2", "2022")
                and r.payload["section"] == "Other Programs" and r.payload["line"].startswith(("Coronavirus", "Public Health"))}
    assert lines(NOTE_2023_10_16 - timedelta(microseconds=1)) == {
        "Coronavirus State and Local Fiscal Recovery Funds": 106.019, "Coronavirus Relief Fund": 29.971}
    assert lines(NOTE_2023_10_16) == {"Coronavirus Relief Fund": 106.019, "Public Health and Social Services Emergency Fund": 29.971}
    gone = [r for r in _run().records if r.payload_kind == "tombstone"]
    assert len(gone) == 14 and {(r.available_at, r.native_order) for r in gone} == {(NOTE_2023_10_16, "2023-10-16")}


def test_the_report_and_its_day_come_from_captured_evidence() -> None:
    """Review finding 9: the report is the publication the first sheet's address cell names, and
    its day is what the Archive's copy of that page prints (51118-2020-03 supplements 56268 of
    2020-03-19, not a report of its file month)."""
    reports = {(r.payload["vintage"], r.payload["publication"], r.payload["report_day"]) for r in _value_records()}
    assert reports == {("2020-03", 56268, "2020-03-19"), ("2021-02", 56970, "2021-02-11"), ("2023-05", 59096, "2023-05-12")}
    first = _values("2020-03", "1", "Deficit (-) or Surplus", "billions of dollars", "2021")[0]
    assert first.availability.reference == "https://web.archive.org/web/20200320020731id_/https://www.cbo.gov/publication/56268#report_day=2020-03-19"


@pytest.mark.parametrize("missing", [
    "wayback/cdx/system-files-2021-02-51118-2021-02-20170101-20261113.json",   # which copy is first
    "wayback/20210318052648/51118-2021-02.xlsx.headers.json",                  # its Last-Modified
    "wayback/20210211195414/publication-56970.html",                           # the report day
])
def test_missing_evidence_serves_nothing_of_the_file(missing: str, tmp_path: Path) -> None:
    """Fail-closed contract: without the listing, the copy's saved headers or the report page,
    nothing shows which copy came first, when the file was written or when its report came out,
    so the file gives no Record, only a Gap; the other files are untouched."""
    selection = write_sample(tmp_path)
    (tmp_path / missing).unlink()
    run = CboProjectionsArchiveBudgetAdapter(tmp_path, selection).run(run_id="test")
    assert {r.logical_key.split("|")[0] for r in run.records} == {"2020-03", "2023-05"}
    assert [g.reason for g in run.gaps] == ["missing_capture:2021-02"]


def test_counts() -> None:
    assert (len(_value_records()), len(_run().records), [g.reason for g in _run().gaps]) == (
        10174, 10188, ["values_before_correction_not_archived:2021-02:1-6"])
