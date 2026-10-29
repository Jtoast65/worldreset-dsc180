"""Treasury daily par yield curve rates from Treasury's yearly CSV files (see README.md).

One Record per tenor and rate date: the par yield as Treasury prints it, visible at 18:00
America/New_York on the rate date. A selection names a range of rate days:

    {"start_day": "2018-10-01", "end_day": "2018-10-31"}

``acquire.py`` saves one file per calendar year the range touches, as ``<year>.csv``. An empty
cell is a Record of kind ``missing`` (not published), never 0 or a carried-forward value; a tenor
gives no Record before the day Treasury started it. A row whose every printed value is zero (the
2017-04-14 Good Friday placeholder of archived copies) is a non-trading day: no Record, no Gap.
"""

from __future__ import annotations

import csv
import io
from datetime import date, time, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local

SOURCE_ID = "treasury-rates"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "treasury-rates-v1"      # raise it whenever a parsing or time rule changes
ZONE = "America/New_York"
RELEASE_TIME = time(18, 0)
LICENSE_TAG = "us-treasury:us-government-public-domain:no-obligations"
# Tenors Treasury added inside the window, and the first rate date of each (Treasury's notes on
# the daily par yield curve). Before it, a tenor's empty cell is not a missing value.
TENOR_STARTS = {"2 Mo": date(2018, 10, 16), "4 Mo": date(2022, 10, 19),
                "1.5 Month": date(2025, 2, 18)}


def year_file(year: int) -> str:
    return f"{year}.csv"


def selected_days(selection: dict[str, Any]) -> tuple[date, date]:
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    if end < start:
        raise ValueError("end_day is before start_day")
    return start, end


class TreasuryRatesAdapter:
    """Read the yearly CSVs of the selected range and emit one Record per tenor and rate date."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start, self.end = selected_days(self.selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        days = [self.start + timedelta(n) for n in range((self.end - self.start).days + 1)]
        recorder.window({day.isoformat(): at_local(day, RELEASE_TIME, ZONE) for day in days})
        skipped: list[str] = []
        for year in range(self.start.year, self.end.year + 1):
            first = max(self.start, date(year, 1, 1))
            try:
                capture = recorder.load(year_file(year))
                rows = list(csv.reader(io.StringIO(capture.path.read_bytes().decode("utf-8-sig"))))
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(year_file(year), f"capture_unavailable:{type(error).__name__}",
                             period=first.isoformat())
                continue
            if not rows or rows[0][:1] != ["Date"]:
                recorder.gap(capture.locator, "unrecognised_header", period=first.isoformat())
                continue
            tenors = [name.strip() for name in rows[0][1:]]
            for row in rows[1:]:
                if not row or not row[0].strip():
                    continue
                try:
                    month, mday, year_text = row[0].strip().split("/")
                    day = date(int(year_text), int(month), int(mday))
                except ValueError:
                    recorder.raw_only_row(capture.locator, f"invalid_date:{row[0]}",
                                          period=first.isoformat())
                    continue
                if not self.start <= day <= self.end:
                    continue
                if day.year != year or len(row) != len(tenors) + 1:
                    recorder.raw_only_row(capture.locator, "row_does_not_fit_file",
                                          period=day.isoformat())
                    continue
                cells = [cell.strip() for cell in row[1:]]
                printed = [cell for cell in cells if cell]
                if printed and all(float(cell) == 0 for cell in printed):
                    skipped.append(day.isoformat())       # a non-trading day's placeholder row
                    continue
                for tenor, cell in zip(tenors, cells):
                    if not cell and day < TENOR_STARTS.get(tenor, date.min):
                        continue
                    recorder.record(rate_record(tenor, day, cell or None, capture))
        return recorder.finish(extras={"all_zero_rows_skipped": skipped})


def rate_record(tenor: str, day: date, value: str | None, capture: Any) -> Record:
    """One tenor on one rate date; ``value`` is the printed decimal string, None when empty."""
    key = f"{tenor}:{day.isoformat()}"
    return Record(
        record_id=f"{SOURCE_ID}:{key}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=key, vintage_key="published", native_order=None,
        available_at=at_local(day, RELEASE_TIME, ZONE),
        availability=AvailabilityEvidence(
            "exact", "source_declared_time",
            f"{capture.url}#rate_date={day.isoformat()};rule=rate-date-18:00-America/New_York"),
        payload_kind="par_yield",
        payload={"tenor": tenor, "rate_date": day.isoformat(), "value": value, "unit": "percent",
                 "kind": "value" if value is not None else "missing",
                 "flag": None if value is not None else "not_published"},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        observed_at=at_local(day, time(0, 0), ZONE),
    )
