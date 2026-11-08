"""EIA Weekly Petroleum Status Report tables from the issue archive's CSV files (see README.md).

One Record per table row as printed in one issue, with every printed column (current week, prior
week, year-ago, differences, ...). The first print of week W is the issue whose current week is
W; its revision is the "prior week" column of the next issue, visible at that issue's time: no
arithmetic across issues. A selection names the issues by archive folder and the captures of the
release schedule page:

    {"issues": ["2025_12_29", "2025_12_31"], "tables": ["1", "4"],
     "schedules": ["schedule/live-20261107/schedule.php"]}

Under the raw root each issue has ``<folder>/table<N>.csv`` (``table5a.csv`` for table 5A), and an
off-schedule issue (an ``_data`` folder) also its page ``<folder>/wpsr_<folder>.php``, the only
evidence of its release day. A regular issue's release day is its folder name. The release time
is the schedule's: 10:30 New York on Wednesday unless a schedule copy lists the issue's day as an
exception (a Thursday at 11:00 or 12:00, a Monday at 17:00), the newest copy listing a day
winning; an off-schedule issue or a non-Wednesday day no copy lists is gated at the end of its
release day. Never the files' Last-Modified.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.wpsr import (
    STANDARD_TIME,
    folder_day,
    is_off_schedule,
    issue_url,
    schedule_exceptions,
    schedule_states_standard_time,
    stated_release_day,
)
from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "eia-wpsr"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-wpsr-v2"      # raise it whenever a parsing or time rule changes
# The tables as the issue pages number them. Table 10 ("U.S. World Crude Oil Prices") is
# discontinued: through 2025 its file holds only "The data on this page are no longer
# available", and from 2025-10-29 it is gone.
ALL_TABLES = ["1", "2", "3", "4", "5", "5A", "6", "7", "8", "9", "11", "12", "13", "14"]
WEDNESDAY = 2
# A region row breaks down the row printed before it: "East Coast (PADD 1)", "PADDs 4 and 5",
# "PADD's 4 & 5", and Cushing ("Cushing" in table 4, "Cushing, Oklahoma" in table 9), the
# storage hub inside PADD 2, which is listed between the PADDs.
_REGION = re.compile(r"PADD|^Cushing")
_WAYBACK_COPY = re.compile(r"web\.archive\.org/web/(\d{14})")


def issue_page(folder: str) -> str:
    return f"{folder}/wpsr_{folder}.php"


def table_file(folder: str, table: str) -> str:
    return f"{folder}/table{table.lower()}.csv"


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
    """Read each selected issue's tables and emit one Record per printed table row."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.issues = list(self.selection["issues"])
        self.tables = list(self.selection.get("tables", ALL_TABLES))
        self.schedules = list(self.selection.get("schedules", []))
        if not self.issues:
            raise ValueError("a selection names at least one issue")
        if unknown := set(self.tables) - set(ALL_TABLES):
            raise ValueError(f"unknown WPSR tables {sorted(unknown, key=str)}; the tables are {ALL_TABLES}")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=max(self.issues, key=folder_day))
        exceptions, standard = self._schedule(recorder)
        timing = {"scheduled": 0, "end_of_day": 0}
        for folder in self.issues:
            released, reference = self._release_day(recorder, folder)
            if released is None:
                continue
            available, evidence = _release_time(folder, released, reference, exceptions, standard)
            timing["end_of_day" if evidence.precision == "day" else "scheduled"] += 1
            tables: dict[str, tuple[CapturedArtifact, list[list[str]]]] = {}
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
                printed, misfits = _table_rows(rows)
                for number in misfits:
                    recorder.raw_only_row(f"{capture.locator}#row={number}", "row_does_not_fit_header")
                seen: Counter[str] = Counter()
                for line, header, values in printed:
                    seen[line] += 1
                    recorder.record(row_record(folder, released, week, table, line, seen[line], header,
                                               values, available, evidence, capture))
        return recorder.finish(extras={"issues_by_release_time": timing})

    def _schedule(self, recorder: RunRecorder) -> tuple[dict[date, tuple[time, str]],
                                                        list[tuple[datetime, str]]]:
        """The alternate release times the schedule copies list, and the copies (time, URL) that
        state the standard Wednesday rule, oldest first.

        For a day several copies list, the newest copy wins: EIA corrects its table. The copies of
        2024-12-16/17 list the 2025 Thursdays at 11:00 a.m., the copies from 2025-01-13 on at
        12:00 p.m.; the copy of 2025-12-28 lists Monday 2025-12-29 at 10:30 a.m., the copy of
        2026-01-18 and the live page at 5:00 p.m., when EIA released it."""
        copies: list[tuple[datetime, str, str]] = []
        for filename in self.schedules:
            try:
                capture = recorder.load(filename)
                page = _decode(capture.path.read_bytes())
            except (OSError, ValueError) as error:
                recorder.gap(filename, f"schedule_unavailable:{type(error).__name__}")
                continue
            copies.append((_copy_time(capture), capture.url, page))
        exceptions: dict[date, tuple[time, str]] = {}
        standard: list[tuple[datetime, str]] = []
        for when, url, page in sorted(copies):
            for day, clock in schedule_exceptions(page).items():
                exceptions[day] = (clock, url)
            if schedule_states_standard_time(page):
                standard.append((when, url))
        return exceptions, standard

    @staticmethod
    def _release_day(recorder: RunRecorder, folder: str) -> tuple[date | None, str]:
        """A regular issue's folder name, which the archive listing files it under (its page's
        "Release Date" is not read: two pages misstate it). An off-schedule issue's page states
        the day it came out; without that page or date the issue is a Gap."""
        if not is_off_schedule(folder):
            return folder_day(folder), f"{issue_url(folder)}#release_date=folder_name"
        try:
            capture = recorder.load(issue_page(folder))
            stated = stated_release_day(_decode(capture.path.read_bytes()))
        except (OSError, ValueError) as error:
            recorder.gap(issue_page(folder), f"release_day_unknown:{type(error).__name__}")
            return None, ""
        if stated is None:
            recorder.gap(capture.locator, "release_day_unknown:no_release_date_on_page")
            return None, ""
        return stated, f"{capture.url}#release_date={stated.isoformat()}"


def _copy_time(capture: CapturedArtifact) -> datetime:
    """When a schedule copy showed the page: a Wayback copy's own timestamp (in the URL it was
    served from, which follows the Archive's redirect to a neighbouring capture), else our capture
    time (the live page)."""
    stamp = _WAYBACK_COPY.search(capture.url)
    if stamp is None:
        return capture.captured_at
    return datetime.strptime(stamp.group(1), "%Y%m%d%H%M%S").replace(tzinfo=UTC)


def _release_time(folder: str, released: date, reference: str,
                  exceptions: dict[date, tuple[time, str]],
                  standard: list[tuple[datetime, str]]) -> tuple[datetime, AvailabilityEvidence]:
    if not is_off_schedule(folder) and released in exceptions:
        clock, url = exceptions[released]
        return at_local(released, clock, ZONE), AvailabilityEvidence(
            "exact", "source_declared_time",
            f"{url}#alternate_release={released.isoformat()}T{clock.isoformat('minutes')}")
    if not is_off_schedule(folder) and released.weekday() == WEDNESDAY and standard:
        # Cite the newest copy stating the rule on or before the release day, else the oldest.
        url = next((url for when, url in reversed(standard) if when.date() <= released), standard[0][1])
        return at_local(released, STANDARD_TIME, ZONE), AvailabilityEvidence(
            "exact", "source_declared_time", f"{url}#standard=Wednesday-10:30;{reference}")
    return end_of_day(released, ZONE), AvailabilityEvidence(
        "day", "source_declared_time", reference, ZONE)


def _current_week(tables: dict[str, tuple[CapturedArtifact, list[list[str]]]]) -> date | None:
    """The issue's current week: the first date column of table 1 (else of any table)."""
    for table in sorted(tables, key=lambda name: name != "1"):
        header = tables[table][1][0]
        stubs = sum(1 for name in header if name.startswith("STUB_"))
        week = _short_date(header[stubs]) if len(header) > stubs else None
        if week is not None:
            return week
    return None


def _table_rows(rows: list[list[str]]) -> tuple[list[tuple[str, list[str], list[str]]], list[int]]:
    """Each printed row of a table file as (line, header, values), and the 1-based numbers of the
    rows whose width differs from their block's header: layout drift, so they are not read.

    A file holds one or more blocks, each opened by its own ``STUB_1`` header row (table 1: stocks,
    then supply and disposition with two stub columns). ``line`` joins a row's labels with " | "
    under the row it breaks down, as the printed table nests them:

    - tables 11, 12 and 14 indent a label two spaces a level under the label above it:
      "  RBOB Regular" after "Motor Gasoline" reads "Motor Gasoline | RBOB Regular | Los Angeles";
      the year their monthly block prints first stays in front ("2025 | Crude Oil | Brent");
    - the other tables print a region right after the row it breaks down: "East Coast (PADD 1)"
      after "Distillate Fuel Oil" reads "Distillate Fuel Oil | East Coast (PADD 1)", and in a
      table with two stub columns the first stays in front ("Refiner Inputs and Utilization |
      Gross Inputs | East Coast (PADD 1)").

    Rows holding only the DOS end-of-file mark (``\\x1a``) some files end with are skipped.
    """
    printed: list[tuple[str, list[str], list[str]]] = []
    misfits: list[int] = []
    for number, row in enumerate(rows, start=1):
        if row and row[0] == "STUB_1":
            stubs = sum(1 for name in row if name.startswith("STUB_"))
            width, header = len(row), [name.strip() for name in row[stubs:]]
            above: list[str] = []                       # the last row's labels, one per indent level
            parents: dict[tuple[str, ...], str] = {}    # the last non-region label per leading stubs
            continue
        if not any(cell.strip() and cell.isprintable() for cell in row):
            continue                                    # blank, or the DOS end-of-file mark
        if len(row) != width:
            misfits.append(number)
            continue
        labels = [cell for cell in row[:stubs] if cell.strip()]
        year = labels[:1] if labels[0].isdigit() else []
        labels = labels[len(year):]
        indented = any(_level(label) for label in labels)
        if indented:
            labels = above[:_level(labels[0])] + labels
        above = labels
        names = [" ".join(label.split()) for label in labels]
        if not indented and _REGION.search(names[-1]):
            # Every region row from 2017 to 2026 follows a row it breaks down; a KeyError here
            # means the layout changed.
            names.insert(-1, parents[tuple(names[:-1])])
        elif not indented:
            parents[tuple(names[:-1])] = names[-1]
        printed.append((" | ".join(year + names), header, [cell.strip() for cell in row[stubs:]]))
    return printed, misfits


def _level(label: str) -> int:
    """A label's indent level: two leading spaces a level."""
    return (len(label) - len(label.lstrip(" "))) // 2


def row_record(folder: str, released: date, week: date | None, table: str, line: str,
               occurrence: int, header: list[str], values: list[str], available: datetime,
               evidence: AvailabilityEvidence, capture: CapturedArtifact) -> Record:
    """One printed row. ``current`` and ``prior`` are its current-week and prior-week columns when
    the table's first two columns are those weeks. ``#2``, ``#3`` ... mark a line the table prints
    again under the same labels: in tables 3 and 9 the "Blended with (Fuel) Ethanol" and "Other"
    rows under Reformulated, then under Conventional; in table 7 "Exports" under each net-import
    total. The CSVs do not print that nesting, and the order is the same in every era."""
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
