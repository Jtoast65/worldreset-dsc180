"""EIA Weekly Petroleum Status Report tables from the issue archive's CSV files (see README.md).

One Record per table row as printed in one issue, with every printed column (current week, prior
week, year-ago, differences, ...). The first print of week W is the issue whose current week is
W; its revision is the "prior week" column of the next issue, visible at that issue's time: no
arithmetic across issues. A selection names the issues by archive folder and the captures of the
release schedule page:

    {"issues": ["2025_12_29", "2025_12_31"], "tables": [1, 4],
     "schedules": ["schedule/live-20261028/schedule.php"]}

Under the raw root each issue has ``<folder>/wpsr_<folder>.php`` (its page, which states the
release day) and ``<folder>/table<N>.csv``. The release time is the schedule's: 10:30 New York on
Wednesday unless a schedule copy lists the issue's day as an exception (a Thursday at 11:00 or
12:00, a Monday at 17:00); an off-schedule issue (an ``_data`` folder) or a non-Wednesday day no
copy lists is gated at the end of its release day. Never the files' Last-Modified.
"""

from __future__ import annotations

import csv
import io
from datetime import date, time
from pathlib import Path
from typing import Any

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.wpsr import (
    STANDARD_TIME,
    folder_day,
    is_off_schedule,
    schedule_exceptions,
    schedule_states_standard_time,
    stated_release_day,
)
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "eia-wpsr"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-wpsr-v1"      # raise it whenever a parsing or time rule changes
ALL_TABLES = list(range(1, 15))
WEDNESDAY = 2


def issue_page(folder: str) -> str:
    return f"{folder}/wpsr_{folder}.php"


def table_file(folder: str, table: int) -> str:
    return f"{folder}/table{table}.csv"


def _short_date(text: str) -> date | None:
    """A header date as the CSVs print it, "11/21/25" (or "1/6/17"); None for any other label."""
    parts = text.strip().split("/")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    month, day, year = (int(part) for part in parts)
    try:
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None


def _decode(data: bytes) -> str:
    """The CSVs are UTF-8, but some print a Windows-1252 dash for "no value"."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252")


class EiaWpsrAdapter:
    """Read each selected issue's page and tables and emit one Record per printed table row."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.issues = list(self.selection["issues"])
        self.tables = [int(table) for table in self.selection.get("tables", ALL_TABLES)]
        if not self.issues:
            raise ValueError("a selection names at least one issue")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=max(self.issues, key=folder_day))
        exceptions: dict[date, tuple[time, str]] = {}
        standard: str | None = None           # the URL of a copy stating the standard rule
        for filename in self.selection.get("schedules", []):
            try:
                capture = recorder.load(filename)
                page = _decode(capture.path.read_bytes())
            except (OSError, ValueError) as error:
                recorder.gap(filename, f"schedule_unavailable:{type(error).__name__}")
                continue
            for day, clock in schedule_exceptions(page).items():
                exceptions.setdefault(day, (clock, capture.url))
            if standard is None and schedule_states_standard_time(page):
                standard = capture.url
        timing = {"scheduled": 0, "end_of_day": 0}
        for folder in self.issues:
            released, reference = self._release_day(recorder, folder)
            if released is None:
                continue
            available, evidence = self._release_time(folder, released, reference, exceptions, standard)
            timing["end_of_day" if evidence.precision == "day" else "scheduled"] += 1
            tables: dict[int, tuple[Any, list[list[str]]]] = {}
            for table in self.tables:
                try:
                    capture = recorder.load(table_file(folder, table))
                    rows = list(csv.reader(io.StringIO(_decode(capture.path.read_bytes()))))
                except (OSError, ValueError) as error:
                    recorder.gap(table_file(folder, table), f"file_missing:{type(error).__name__}")
                    continue
                if not rows or not rows[0] or rows[0][0] != "STUB_1":
                    recorder.gap(capture.locator, "unrecognised_header")
                    continue
                tables[table] = (capture, rows)
            week = _current_week(tables)
            for table, (capture, rows) in tables.items():
                seen: dict[str, int] = {}
                for row in rows:
                    if row and row[0] == "STUB_1":          # a table's header, or a second block's
                        stubs = sum(1 for name in row if name.startswith("STUB_"))
                        header = [name.strip() for name in row[stubs:]]
                        continue
                    if not any(cell.strip() and cell.isprintable() for cell in row):
                        continue                            # blank, or the DOS end-of-file mark
                    line = " | ".join(" ".join(cell.split()) for cell in row[:stubs])
                    seen[line] = seen.get(line, 0) + 1
                    recorder.record(row_record(
                        folder, released, week, table, line, seen[line], header,
                        [cell.strip() for cell in row[stubs:]], available, evidence, capture))
        return recorder.finish(extras={"issues_by_release_time": timing})

    def _release_day(self, recorder: RunRecorder, folder: str) -> tuple[date | None, str]:
        """The day the issue's page states; a regular issue's folder name when the page is
        missing; None (a Gap) for an off-schedule issue without its page."""
        try:
            capture = recorder.load(issue_page(folder))
            stated = stated_release_day(_decode(capture.path.read_bytes()))
            if stated is not None:
                return stated, f"{capture.url}#release_date={stated.isoformat()}"
            recorder.gap(capture.locator, "no_release_date_on_page")
        except (OSError, ValueError) as error:
            recorder.gap(issue_page(folder), f"issue_page_unavailable:{type(error).__name__}")
        if is_off_schedule(folder):
            recorder.gap(folder, "release_day_unknown")
            return None, ""
        return folder_day(folder), f"archive/{folder}#release_date=folder_name"

    @staticmethod
    def _release_time(folder: str, released: date, reference: str,
                      exceptions: dict[date, tuple[time, str]],
                      standard: str | None) -> tuple[Any, AvailabilityEvidence]:
        if not is_off_schedule(folder) and released in exceptions:
            clock, url = exceptions[released]
            return at_local(released, clock, ZONE), AvailabilityEvidence(
                "exact", "source_declared_time",
                f"{url}#alternate_release={released.isoformat()}T{clock.isoformat('minutes')}")
        if not is_off_schedule(folder) and released.weekday() == WEDNESDAY and standard:
            return at_local(released, STANDARD_TIME, ZONE), AvailabilityEvidence(
                "exact", "source_declared_time", f"{standard}#standard=Wednesday-10:30;{reference}")
        return end_of_day(released, ZONE), AvailabilityEvidence(
            "day", "source_declared_time", reference, ZONE)


def _current_week(tables: dict[int, tuple[Any, list[list[str]]]]) -> date | None:
    """The issue's current week: the first date column of table 1 (else of any table)."""
    for table in sorted(tables, key=lambda number: number != 1):
        header = tables[table][1][0]
        stubs = sum(1 for name in header if name.startswith("STUB_"))
        week = _short_date(header[stubs]) if len(header) > stubs else None
        if week is not None:
            return week
    return None


def row_record(folder: str, released: date, week: date | None, table: int, line: str,
               occurrence: int, header: list[str], values: list[str], available: Any,
               evidence: AvailabilityEvidence, capture: Any) -> Record:
    """One printed row. ``current`` and ``prior`` are its current-week and prior-week columns when
    the table's first two columns are those weeks."""
    first = _short_date(header[0]) if header else None
    second = _short_date(header[1]) if len(header) > 1 else None
    weekly = week is not None and first == week and second is not None
    logical = f"table{table}:{line}" + (f"#{occurrence}" if occurrence > 1 else "")
    return Record(
        record_id=f"{SOURCE_ID}:{logical}:{folder}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=logical, vintage_key=folder,
        native_order=f"{released.isoformat()}:{week.isoformat() if week else ''}",
        available_at=available, availability=evidence, payload_kind="table_row",
        payload={"table": table, "line": line, "issue_date": released.isoformat(),
                 "week_ending": week.isoformat() if week else None, "header": header,
                 "values": values,
                 "current": values[0] if weekly and values else None,
                 "prior": values[1] if weekly and len(values) > 1 else None,
                 "prior_week": second.isoformat() if weekly else None},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
    )
