"""Treasury daily par yield curve: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.treasury_rates.adapter import TreasuryRatesAdapter
from worldreset.core.models import Record

CAPTURED = datetime(2026, 10, 28, 12, 0, tzinfo=UTC)
URL = "https://home.treasury.gov/daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"

FILE_2018 = (
    'Date,"1 Mo","2 Mo","3 Mo","10 Yr"\n'
    "11/05/2018,2.20,2.27,2.33,3.20\n"
    "11/02/2018,2.19,,2.31,3.22\n"         # an empty 2 Mo cell after the tenor started
    "10/16/2018,2.19,2.22,2.30,3.16\n"     # the 2 Mo tenor's first day
    "10/15/2018,2.17,,2.31,3.16\n"         # before it: no 2 Mo Record
)
FILE_2017 = (
    'Date,"1 Mo","3 Mo","10 Yr"\n'
    "04/14/2017,0.00,0.00,0.00\n"          # the Good Friday placeholder of archived copies
    "04/13/2017,0.76,0.81,2.24\n"
)


def _write(raw_root: Path, year: int, body: str) -> None:
    record_capture(raw_root, f"{year}.csv", URL.format(year=year), body.encode(),
                   captured_at=CAPTURED, content_type="text/csv; charset=UTF-8")


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The 2018 file around the 2 Mo tenor's start and the DST change of 2018-11-04."""
    _write(raw_root, 2018, FILE_2018)
    return {"start_day": "2018-10-15", "end_day": "2018-11-05"}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = TreasuryRatesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run.records)
    # 18:00 New York: 22:00 UTC under daylight time, 23:00 UTC after the change of 2018-11-04.
    assert records["10 Yr:2018-10-16"].available_at == datetime(2018, 10, 16, 22, 0, tzinfo=UTC)
    assert records["10 Yr:2018-11-05"].available_at == datetime(2018, 11, 5, 23, 0, tzinfo=UTC)
    assert records["10 Yr:2018-10-16"].payload == {
        "tenor": "10 Yr", "rate_date": "2018-10-16", "value": "3.16", "unit": "percent",
        "kind": "value", "flag": None}
    # A tenor opens at its first day; an empty cell after that is a missing value, never 0.
    assert "2 Mo:2018-10-15" not in records
    assert records["2 Mo:2018-10-16"].payload["value"] == "2.22"
    missing = records["2 Mo:2018-11-02"].payload
    assert (missing["value"], missing["kind"], missing["flag"]) == (None, "missing", "not_published")
    assert len(run.records) == 4 * 4 - 1 and not run.gaps
    assert run.manifest.complete_coverage_frontier == datetime(2018, 11, 5, 23, 0, tzinfo=UTC)


def test_an_all_zero_row_is_a_non_trading_day_without_record_or_gap(tmp_path: Path) -> None:
    _write(tmp_path, 2017, FILE_2017)
    run = TreasuryRatesAdapter(tmp_path, {"start_day": "2017-04-13", "end_day": "2017-04-14"}).run(run_id="t")
    assert sorted(_by_key(run.records)) == ["1 Mo:2017-04-13", "10 Yr:2017-04-13", "3 Mo:2017-04-13"]
    assert not run.gaps and run.extras["all_zero_rows_skipped"] == ["2017-04-14"]


def test_a_missing_year_file_is_a_gap_and_the_other_year_still_reads(tmp_path: Path) -> None:
    _write(tmp_path, 2018, FILE_2018)
    run = TreasuryRatesAdapter(tmp_path, {"start_day": "2017-12-29", "end_day": "2018-10-16"}).run(run_id="t")
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [("2017.csv", "capture_unavailable:FileNotFoundError")]
    assert {record.payload["rate_date"] for record in run.records} == {"2018-10-15", "2018-10-16"}
    assert run.manifest.complete_coverage_frontier is None      # the window's first day has a Gap


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: par yields, one of them missing."""
    return list(TreasuryRatesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
