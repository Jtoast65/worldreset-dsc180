"""EIA-930 daily electricity demand from the Hourly Electric Grid Monitor workbooks (see README.md).

One Record per respondent (a balancing authority, a region or US48) and local day: EIA's daily
demand total from the workbook's ``Published Daily Data`` sheet, and from its ``Published Hourly
Data`` sheet the day's peak hourly demand with the UTC end of that hour and how many hours EIA
imputed or adjusted. A selection names the workbooks by respondent file name, the day range and,
optionally, six-month files (checked and listed, not read into Records yet):

    {"respondents": ["Region_US48", "AVA"], "start_day": "2025-03-07", "end_day": "2025-03-11",
     "six_month": ["sixmonth/EIA930_BALANCE_2025_Jan_Jun.csv"]}

The workbooks are today's snapshot of every hour since July 2015, so each value is the current
one, not the first print (flag ``revised_not_first_print``). A day is visible the next day at
10:00 New York: EIA posts each hour's demand an hour after it ends
and the previous day's other series by 10:00 a.m., so the whole day is public by then.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.dnav import printed
from worldreset.adapters._eia.grid930 import (
    SIX_MONTH_FAMILIES,
    DailyRow,
    HourlyRow,
    daily_rows,
    hourly_rows,
    six_month_header,
)
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local

SOURCE_ID = "eia-electricity-930-daily"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-electricity-930-daily-v1"      # raise it whenever a parsing or time rule changes
DAILY_TIME = time(10, 0)
# "Electricity demand is available one hour after the end of each hour. Yesterday's net generation
# by energy source and tomorrow's demand forecasts are available by 10:00 a.m. each day."
EVIDENCE_URL = "https://www.eia.gov/todayinenergy/detail.php?id=46116"
FLAG = "revised_not_first_print"


def workbook_file(respondent: str) -> str:
    return f"gridmonitor/{respondent}.xlsx"


def available_at(day: date) -> datetime:
    return at_local(day + timedelta(1), DAILY_TIME, ZONE)


def selected_days(selection: dict[str, Any]) -> tuple[date, date]:
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    if end < start:
        raise ValueError("end_day is before start_day")
    return start, end


def _family(filename: str) -> str:
    name = Path(filename).name
    for family in SIX_MONTH_FAMILIES:
        if name.startswith(f"EIA930_{family}_"):
            return family
    raise ValueError(f"not a six-month file name: {filename}")


class EiaElectricity930DailyAdapter:
    """Read each selected workbook and emit one Record per respondent and local day."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.respondents = list(self.selection["respondents"])
        self.start, self.end = selected_days(self.selection)
        if not self.respondents:
            raise ValueError("a selection names at least one respondent")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        days = [self.start + timedelta(n) for n in range((self.end - self.start).days + 1)]
        recorder.window({day.isoformat(): available_at(day) for day in days})
        checked = self._check_six_month(recorder)
        for name in self.respondents:
            try:
                capture = recorder.load(workbook_file(name))
                book = openpyxl.load_workbook(capture.path, read_only=True, data_only=True)
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(workbook_file(name), f"capture_unavailable:{type(error).__name__}",
                             period=self.start.isoformat())
                continue
            try:
                daily = [row for row in daily_rows(book) if self.start <= row.local_date <= self.end]
                hourly = [row for row in hourly_rows(book) if self.start <= row.local_date <= self.end]
            except (ValueError, TypeError) as error:
                recorder.gap(capture.locator, f"layout_unrecognised:{error}", period=self.start.isoformat())
                continue
            finally:
                book.close()
            hours: dict[date, list[HourlyRow]] = defaultdict(list)
            for row in hourly:
                hours[row.local_date].append(row)
            by_day = {row.local_date: row for row in daily}
            for day in days:
                row = by_day.get(day)
                if row is None:
                    recorder.gap(f"{capture.locator}#{name}:{day}", "day_not_in_workbook",
                                 period=day.isoformat())
                elif row.demand is None:
                    recorder.raw_only_row(f"{capture.locator}#{row.respondent}:{day}",
                                          "no_demand_published", period=day.isoformat())
                else:
                    recorder.record(day_record(row, hours.get(day, []), capture))
        return recorder.finish(extras={"six_month_files_checked": checked})

    def _check_six_month(self, recorder: RunRecorder) -> dict[str, int]:
        """Load each six-month file and check its header; interchange and sub-region Records are
        on hold, so the files are listed and counted here only."""
        checked: dict[str, int] = {}
        for filename in self.selection.get("six_month", []):
            try:
                capture = recorder.load(filename)
                with capture.path.open(encoding="utf-8-sig") as stream:
                    six_month_header(_family(filename), stream.readline())
                    checked[filename] = sum(1 for line in stream if line.strip())
            except (OSError, ValueError) as error:
                recorder.gap(filename, f"six_month_file_unusable:{type(error).__name__}",
                             period=self.start.isoformat())
        return checked


def _peak(hours: list[HourlyRow]) -> tuple[float | None, datetime | None]:
    """The day's highest hourly demand (EIA's adjusted value where the sheet has one) and the UTC
    end of that hour; the first such hour on a tie."""
    best: tuple[float | None, datetime | None] = (None, None)
    for hour in sorted(hours, key=lambda row: row.utc_end):
        value = hour.adjusted if hour.adjusted is not None else hour.demand
        if value is not None and (best[0] is None or value > best[0]):
            best = (value, hour.utc_end)
    return best


def day_record(row: DailyRow, hours: list[HourlyRow], capture: Any) -> Record:
    peak, peak_hour = _peak(hours)
    has_flags = any(hour.adjusted is not None or hour.imputed is not None for hour in hours)
    logical = f"{row.respondent}:{row.local_date.isoformat()}"
    return Record(
        record_id=f"{SOURCE_ID}:{logical}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=logical, vintage_key="published", native_order=None,
        available_at=available_at(row.local_date),
        availability=AvailabilityEvidence(
            "exact", "source_declared_time",
            f"{EVIDENCE_URL}#hourly_demand_one_hour_after;daily_gate=next_day_10:00_eastern;"
            f"local_date={row.local_date.isoformat()}"),
        payload_kind="daily_demand",
        payload={"respondent": row.respondent, "local_date": row.local_date.isoformat(),
                 "time_zone": row.time_zone, "demand_mwh": printed(row.demand),
                 "peak_mw": printed(peak) if peak is not None else None,
                 "peak_hour_ending_utc": peak_hour.isoformat().replace("+00:00", "Z") if peak_hour else None,
                 "hours": len(hours),
                 "imputed_hours": sum(1 for hour in hours if hour.imputed is not None) if has_flags else None,
                 "adjusted_hours": sum(1 for hour in hours if hour.adjusted is not None
                                       and hour.adjusted != hour.demand) if has_flags else None,
                 "flag": FLAG},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
    )
