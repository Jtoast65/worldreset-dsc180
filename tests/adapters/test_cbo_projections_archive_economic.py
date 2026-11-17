"""CBO economic projections archive: the first copy's values at the end of the report day."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cbo_workbooks import OUTLOOK_2017, economic_book, save_copy

from worldreset.adapters.cbo_projections_archive_economic.adapter import (
    CboProjectionsArchiveEconomicAdapter,
)
from worldreset.core.models import Record

URL = "https://www.cbo.gov/sites/default/files/recurringdata/51135-2017-01-economicprojections.xlsx"


def write_sample(raw_root: Path) -> dict[str, Any]:
    first = save_copy(raw_root, URL, "20170201000000", "51135-2017-01.xlsx", economic_book(),
                      last_modified="Tue, 24 Jan 2017 15:00:00 GMT")
    return {"family": "51135", "files": [{"vintage": "2017-01", "url": URL,
                                          "report": {"title": OUTLOOK_2017, "day": "2017-01-24"},
                                          "copies": [first]}]}


def _run(raw_root: Path):
    return CboProjectionsArchiveEconomicAdapter(raw_root, write_sample(raw_root)).run(run_id="test")


def test_quarterly_and_annual_values_open_at_the_end_of_the_report_day(tmp_path: Path) -> None:
    run = _run(tmp_path)
    assert {r.available_at for r in run.records} == {datetime(2017, 1, 25, 4, 59, 59, 999999, tzinfo=UTC)}
    gdp = {r.payload["period"]: r.payload["value"] for r in run.records if r.payload["variable"] == "Real GDP"}
    assert gdp == {"2017Q1": 2.2, "2017Q2": 2.4, "2017Q3": 2.1, "2017Q4": 2.0, "2018Q1": 1.9}
    cpi = [r for r in run.records if r.payload["frequency"] == "calendar year" and r.payload["period"] == "2018"]
    assert [(r.payload["variable"], r.payload["unit"], r.payload["section"], r.payload["value"]) for r in cpi] == [
        ("Consumer Price Index, All Urban Consumers (CPI-U)", "Percentage change", "Prices", 2.4)]
    unemployment = [r for r in run.records if r.payload["variable"].startswith("Unemployment")]
    assert {r.payload["section"] for r in unemployment} == {"Labor"}
    assert len({r.logical_key for r in run.records}) == len(run.records)
    assert not run.gaps


def test_real_sample_keeps_the_printed_rates() -> None:
    root = Path(__file__).resolve().parents[2] / "samples" / "cbo-projections-archive-economic"
    run = CboProjectionsArchiveEconomicAdapter(root, json.loads((root / "selection.json").read_text())).run(run_id="test")
    assert not run.gaps and {r.available_at for r in run.records} == {datetime(2017, 1, 25, 4, 59, 59, 999999, tzinfo=UTC)}
    gdp = {(r.payload["frequency"], r.payload["unit"], r.payload["period"]): r.payload["value"]
           for r in run.records if r.payload["variable"] == "Real GDP"}
    assert gdp[("calendar year", "Percentage change", "2018")] == 2.011
    assert gdp[("quarterly", "Percentage change, annual rate", "2017Q4")] == 2.02
    assert gdp[("calendar year", "Billions of 2009 dollars", "2018")] == 17382.6
    unemployment = [r.payload["value"] for r in run.records if r.payload["variable"].startswith("Unemployment Rate")
                    and r.payload["frequency"] == "calendar year" and r.payload["period"] == "2018"]
    assert unemployment == [4.437]


def sample_records(tmp_path: Path) -> list[Record]:
    return list(_run(tmp_path).records)
