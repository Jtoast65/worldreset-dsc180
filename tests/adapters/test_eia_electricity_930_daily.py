"""EIA-930 daily electricity demand: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

import io
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_electricity_930_daily.acquire import (
    filtered_six_month,
    filtered_workbook,
    six_month_names,
)
from worldreset.adapters.eia_electricity_930_daily.adapter import EiaElectricity930DailyAdapter
from worldreset.core.models import Record

CAPTURED = datetime(2026, 10, 28, tzinfo=UTC)
BA_HOURLY = ["BA", "UTC time", "Local date", "Hour", "Local time", "Time zone", "Demand forecast",
             "Demand", "Net generation", "Imputed demand", "Adjusted demand"]
REGION_HOURLY = ["Region", "UTC time", "Local date", "Hour", "Local time", "Time zone",
                 "Demand forecast", "Demand"]
DAILY = ["{first}", "Local date", "Time zone", "Demand forecast", "Demand"]
BALANCE = ('"Balancing Authority","Data Date","Hour Number","Local Time at End of Hour",'
           '"UTC Time at End of Hour","Demand (MW)"\n'
           "AVA,03/07/2025,1,03/07/2025 1:00:00 AM,03/07/2025 9:00:00 AM,1300\n"
           "CISO,03/07/2025,1,03/07/2025 1:00:00 AM,03/07/2025 9:00:00 AM,21000\n"
           "AVA,03/12/2025,1,03/12/2025 1:00:00 AM,03/12/2025 8:00:00 AM,1250\n")


def _workbook(first: str, hourly_header: list[str], hourly: list[list[Any]], daily: list[list[Any]]) -> bytes:
    book = openpyxl.Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("Published Hourly Data")
    sheet.append(hourly_header)
    for row in hourly:
        sheet.append([first, *row])
    sheet = book.create_sheet("Published Daily Data")
    sheet.append([name.format(first="BA" if first != "US48" else "Region") for name in DAILY])
    for row in daily:
        sheet.append([first, *row])
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def _hour(utc: datetime, day: date, *values: Any) -> list[Any]:
    naive = utc.replace(tzinfo=None)                 # a workbook's cells carry no zone
    return [naive, datetime.combine(day, datetime.min.time()), 1, naive, "Pacific", None, *values]


def write_sample(raw_root: Path) -> dict[str, Any]:
    """US48 (a region sheet: no imputed or adjusted columns) and Avista (AVA) for 2025-03-07..09,
    the spring clock change; AVA has an imputed hour, and no demand on 2025-03-08."""
    d7, d8, d9 = date(2025, 3, 7), date(2025, 3, 8), date(2025, 3, 9)
    us48 = _workbook("US48", REGION_HOURLY,
                     [_hour(datetime(2025, 3, 7, 23, tzinfo=UTC), d7, 455000), _hour(datetime(2025, 3, 8, 0, tzinfo=UTC), d7, 461000),
                      _hour(datetime(2025, 3, 9, 23, tzinfo=UTC), d9, 430500)],
                     [[d7, "Eastern", None, 10800000], [d8, "Eastern", None, 10500000],
                      [d9, "Eastern", None, 10250000]])
    ava = _workbook("AVA", BA_HOURLY,
                    [_hour(datetime(2025, 3, 7, 9, tzinfo=UTC), d7, 1300, 400, None, 1300),
                     _hour(datetime(2025, 3, 8, 2, tzinfo=UTC), d7, None, 400, 1420, 1420),     # imputed: the peak
                     _hour(datetime(2025, 3, 8, 3, tzinfo=UTC), d7, 9999, 400, 1350, 1350)],    # anomalous, replaced
                    [[d7, "Pacific", None, 30500], [d8, "Pacific", None, None]])    # 2025-03-09 absent
    record_capture(raw_root, "gridmonitor/Region_US48.xlsx",
                   "https://www.eia.gov/electricity/gridmonitor/knownissues/xls/Region_US48.xlsx",
                   us48, captured_at=CAPTURED)
    record_capture(raw_root, "gridmonitor/AVA.xlsx",
                   "https://www.eia.gov/electricity/gridmonitor/knownissues/xls/AVA.xlsx", ava,
                   captured_at=CAPTURED)
    record_capture(raw_root, "sixmonth/EIA930_BALANCE_2025_Jan_Jun.csv",
                   "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_BALANCE_2025_Jan_Jun.csv",
                   BALANCE.encode(), captured_at=CAPTURED)
    return {"respondents": ["Region_US48", "AVA"], "start_day": "2025-03-07", "end_day": "2025-03-09",
            "six_month": ["sixmonth/EIA930_BALANCE_2025_Jan_Jun.csv"]}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = EiaElectricity930DailyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run.records)
    # The next day at 10:00 New York: EST before the clock change, EDT from 2025-03-09 on.
    assert records["US48:2025-03-07"].available_at == datetime(2025, 3, 8, 15, 0, tzinfo=UTC)
    assert records["US48:2025-03-08"].available_at == datetime(2025, 3, 9, 14, 0, tzinfo=UTC)
    assert records["US48:2025-03-09"].availability.precision == "exact"
    us = records["US48:2025-03-07"].payload
    assert us == {"respondent": "US48", "local_date": "2025-03-07", "time_zone": "Eastern",
                  "demand_mwh": "10800000", "peak_mw": "461000",
                  "peak_hour_ending_utc": "2025-03-08T00:00:00Z", "hours": 2,
                  "imputed_hours": None, "adjusted_hours": None, "flag": "revised_not_first_print"}
    # A balancing authority: the peak is EIA's adjusted value, and replaced hours are counted.
    ava = records["AVA:2025-03-07"].payload
    assert (ava["demand_mwh"], ava["peak_mw"], ava["peak_hour_ending_utc"]) == ("30500", "1420",
                                                                               "2025-03-08T02:00:00Z")
    assert (ava["imputed_hours"], ava["adjusted_hours"]) == (2, 2)
    # No demand published is a raw-only row, a day not in the workbook a Gap; neither is a Record.
    assert sorted(gap.reason for gap in run.gaps) == ["day_not_in_workbook", "no_demand_published"]
    assert len(run.records) == 4
    assert run.extras["six_month_files_checked"] == {"sixmonth/EIA930_BALANCE_2025_Jan_Jun.csv": 3}


def test_a_missing_workbook_and_a_bad_six_month_file_are_gaps(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["respondents"].append("CISO")
    record_capture(tmp_path, "sixmonth/EIA930_SUBREGION_2025_Jan_Jun.csv", "https://example.org/s.csv",
                   b'"Balancing Authority","Data Date"\n', captured_at=CAPTURED)
    selection["six_month"].append("sixmonth/EIA930_SUBREGION_2025_Jan_Jun.csv")
    run = EiaElectricity930DailyAdapter(tmp_path, selection).run(run_id="t")
    reasons = sorted(gap.reason for gap in run.gaps)
    assert "capture_unavailable:FileNotFoundError" in reasons
    assert "six_month_file_unusable:ValueError" in reasons


def test_filtered_copies_keep_only_the_window(tmp_path: Path) -> None:
    write_sample(tmp_path)
    body = (tmp_path / "gridmonitor/AVA.xlsx").read_bytes()
    book = openpyxl.load_workbook(io.BytesIO(filtered_workbook(body, date(2025, 3, 7), date(2025, 3, 7))))
    assert book.sheetnames == ["Published Hourly Data", "Published Daily Data"]
    assert book["Published Daily Data"].max_row == 2 and book["Published Hourly Data"].max_row == 4
    kept = filtered_six_month(BALANCE.encode(), "BALANCE", {"AVA"}, date(2025, 3, 7), date(2025, 3, 11))
    assert kept.decode().count("\n") == 2 and "CISO" not in kept.decode()
    assert six_month_names(date(2025, 6, 30), date(2025, 7, 1))[::3] == [
        "EIA930_BALANCE_2025_Jan_Jun.csv", "EIA930_BALANCE_2025_Jul_Dec.csv"]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: daily demand per respondent."""
    return list(EiaElectricity930DailyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
