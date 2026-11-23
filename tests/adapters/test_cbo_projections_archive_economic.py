"""CBO economic projections archive on its real sample (samples/cbo-projections-archive-economic/):
51135-2020-01, whose first copy carries a note of 2020-02-04 naming no table, and 51135-2025-09,
first captured five months after its report and written on the report day. Values checked by eye
against the workbooks."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from worldreset.adapters.cbo_projections_archive_economic.adapter import (
    CboProjectionsArchiveEconomicAdapter,
)
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "cbo-projections-archive-economic"
FEB_4_2020 = datetime(2020, 2, 5, 4, 59, 59, 999999, tzinfo=UTC)          # end of 2020-02-04, New York (EST)
REPORT_2020_01 = datetime(2020, 1, 29, 4, 59, 59, 999999, tzinfo=UTC)     # end of 2020-01-28
REPORT_2025_09 = datetime(2025, 9, 13, 3, 59, 59, 999999, tzinfo=UTC)    # end of 2025-09-12, New York (EDT)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample; its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the real sample."""
    return list(_run().records)


@cache
def _run() -> AdapterRun:
    return CboProjectionsArchiveEconomicAdapter(SAMPLE, json.loads((SAMPLE / "selection.json").read_text())).run(run_id="test")


def _value(vintage: str, table: str, variable: str, unit: str, period: str) -> Record:
    found = [r for r in _run().records if (r.payload["vintage"], r.payload["table"], r.payload["variable"],
                                          r.payload["unit"], r.payload["period"]) == (vintage, table, variable, unit, period)]
    assert len(found) == 1, found
    return found[0]


def test_growth_rows_under_a_variable_are_read() -> None:
    """Review finding 4: the rows under a variable with values and a unit but no label (growth
    rates, percentages of GDP; 42% of the values) were dropped without a Gap."""
    assert _value("2020-01", "quarterly", "Real GDP", "Billions of chained (2012) dollars", "2019Q3").payload["value"] == 19121.1
    growth = _value("2020-01", "quarterly", "Real GDP", "Percentage change, annual rate", "2019Q3")
    assert (growth.payload["value"], growth.payload["section"], growth.payload["frequency"]) == (2.102, "Output", "quarterly")
    assert _value("2020-01", "calendar year", "Real GDP", "Percentage change, annual rate", "2021").payload["value"] == 1.946


def test_kind_follows_the_shading() -> None:
    """The sheets say "Forecast values are shaded": 2019Q3 real GDP was history in January 2020,
    2019Q4 a projection; one quarter can differ by variable (2025-09: unemployment 2025Q2
    actual, 2025Q3 projected)."""
    assert _value("2020-01", "quarterly", "Real GDP", "Percentage change, annual rate", "2019Q3").payload["kind"] == "actual"
    assert _value("2020-01", "quarterly", "Real GDP", "Percentage change, annual rate", "2019Q4").payload["kind"] == "projected"
    unemployment = "Unemployment rate, civilian, 16 years or older"
    assert [_value("2025-09", "quarterly", unemployment, "Percent", period).payload["kind"]
            for period in ("2025Q2", "2025Q3")] == ["actual", "projected"]
    # The payload kind follows it, and puts the projections in the forecasts vertical (SPEC).
    assert {(r.payload["kind"], r.payload_kind) for r in _run().records} == {
        ("actual", "history"), ("projected", "forecast")}


def test_a_note_naming_no_table_opens_the_whole_file_at_its_day() -> None:
    """The report (56020, read from the first sheet's publication cell) came out on 2020-01-28;
    the first copy's note "On February 4, 2020, CBO corrected values for the capital services
    index ..." names no table, so every value opens at the end of 2020-02-04, and the week
    before is a Gap per sheet."""
    records = [r for r in _run().records if r.payload["vintage"] == "2020-01"]
    assert {(r.available_at, r.payload["posted"], r.payload["publication"], r.payload["report_day"])
            for r in records} == {(FEB_4_2020, "2020-02-04", 56020, "2020-01-28")}
    assert "#note=On February 4, 2020, CBO corrected values" in records[0].availability.reference
    assert sorted((g.reason, g.time_range) for g in _run().gaps if ":2020-01" in g.reason) == [
        (f"values_before_correction_not_archived:2020-01:{sheet}", (REPORT_2020_01.isoformat(), FEB_4_2020.isoformat()))
        for sheet in ("calendar year", "fiscal year", "quarterly")]


def test_a_first_copy_captured_late_opens_at_the_end_of_its_report_day() -> None:
    """51135-2025-09's report came out on 2025-09-12 and the Archive first copied the file on
    2026-02-11. Nothing shows a later version (no note; written 2025-09-12 16:10:53 UTC), so its
    values open at the end of the report day, with no Gap: a print nothing can trace is accepted."""
    records = [r for r in _run().records if r.payload["vintage"] == "2025-09"]
    assert {(r.available_at, r.availability.precision, r.availability.basis) for r in records} == {
        (REPORT_2025_09, "day", "source_declared_time")}
    assert not [g for g in _run().gaps if ":2025-09" in g.reason]


def test_no_value_opens_before_the_end_of_its_report_day() -> None:
    assert min(r.available_at for r in _run().records) == FEB_4_2020
    assert len(_run().records) == 12810 and len(_run().gaps) == 3
