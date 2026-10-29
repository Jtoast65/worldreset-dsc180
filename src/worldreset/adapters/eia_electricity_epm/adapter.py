"""EIA Electric Power Monthly tables from each issue's table ZIP (see README.md).

One Record per printed cell (row x column) of a matrix table in one issue, or per listed row of a
listing table (6.3-6.6: generating units added, retired or planned). The first version reads only
the tables the questions use (``SCOPE``). A selection names the issues by their archive name (the
month EIA released them in) and the copies of the EPM page whose "Release Date" line dates them:

    {"issues": ["september2026", "october2026"],
     "pages": ["page/live-20261029/monthly.html", "wayback/20260925120000/monthly.html"]}

Under the raw root each issue is ``<name>.zip`` holding ``Table_<n>_<nn>[_<X>].xlsx`` files. An
issue is visible at the end of its release day in New York, the day a page copy states for it
("Data for August 2026 Release Date: October 23, 2026"). An issue no copy dates is a Gap and has
no Records; only a development selection with ``"release_day_fallback": "end_of_issue_month"``
opens it at the end of the month it was released in instead (flag ``release_day_from_issue_month``).
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.dnav import printed
from worldreset.adapters._eia.wpsr import text_of
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day, end_of_month

SOURCE_ID = "eia-electricity-epm"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-electricity-epm-v1"      # raise it whenever a parsing or time rule changes
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
          "october", "november", "december"]
# Xinyue's first-version scope: prices (5.3, 5.6.A/B), sales (5.4.A/B), generation by source
# (1.1), capacity additions and retirements (every 6.x table).
SCOPE = re.compile(r"Table_(1_01|5_03|5_04_[AB]|5_06_[AB]|6_\d{2}(?:_[A-Z])?)\.xlsx", re.IGNORECASE)
LISTING_HEADER = ("Year", "Month", "Entity ID")
# The first column's header of each matrix layout; a table whose header names none is a Gap.
STUBS = {"Period", "Year/Month", "Census Division and State", "Technology"}
SECOND_STUBS = {"Capacity Source"}
_NAME = re.compile(r"([a-z]+)(\d{4})")
_DATA_FOR = re.compile(r"Data for ([A-Z][a-z]+) (\d{4})")
_RELEASE = re.compile(r"Release Date:\s*([A-Z][a-z]+)\.? (\d{1,2}), (\d{4})")
_MONTH_YEAR = re.compile(r"\b([A-Z][a-z]+) (\d{4})\b")
FALLBACK = "end_of_issue_month"
PAGE_URL = "https://www.eia.gov/electricity/monthly/"


@dataclass(frozen=True)
class Issue:
    name: str             # "october2026": the month EIA released it in
    month: str            # "2026-10"


def parse_issue(name: str) -> Issue:
    match = _NAME.fullmatch(name)
    if not match or match.group(1) not in MONTHS:
        raise ValueError(f"not an issue name: {name!r}")
    return Issue(name, f"{match.group(2)}-{MONTHS.index(match.group(1)) + 1:02d}")


def zip_file(name: str) -> str:
    return f"{name}.zip"


def page_release(page_html: str) -> tuple[str | None, date] | None:
    """The data month ("2026-08") and release day a copy of the EPM page states, or None."""
    text = text_of(page_html)
    found = _RELEASE.search(text)
    if not found:
        return None
    month = found.group(1).lower()
    if month not in MONTHS:
        return None
    released = date(int(found.group(3)), MONTHS.index(month) + 1, int(found.group(2)))
    data = _DATA_FOR.search(text)
    data_month = (f"{data.group(2)}-{MONTHS.index(data.group(1).lower()) + 1:02d}"
                  if data and data.group(1).lower() in MONTHS else None)
    return data_month, released


def table_id(member: str) -> str:
    """"Table_5_04_A.xlsx" -> "5.4.A"; "Table_6_07_C.xlsx" -> "6.7.C"."""
    parts = Path(member).stem.split("_")[1:]
    return ".".join([str(int(parts[0])), str(int(parts[1])), *[part.upper() for part in parts[2:]]])


def _clean(value: Any) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _cell(value: Any) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return printed(value)
    return _clean(value)


def _month_of(text: str) -> str | None:
    """"November 2024" in a label -> "2024-11" (a single month, not a year-to-date span)."""
    if "YTD" in text or "Year-to-Date" in text:
        return None
    found = [m for m in _MONTH_YEAR.finditer(text) if m.group(1).lower() in MONTHS]
    if len(found) != 1:
        return None
    return f"{found[0].group(2)}-{MONTHS.index(found[0].group(1).lower()) + 1:02d}"


@dataclass(frozen=True)
class Cell:
    row: str
    column: str | None
    value: str | None
    period: str | None
    observed_month: str | None
    listed: dict[str, str] | None = None


def _expand_merges(sheet: Any, rows: list[list[Any]], start: int, end: int) -> None:
    """Give every cell of a merged range in the header rows start..end-1 the range's value."""
    for merged in sheet.merged_cells.ranges:
        top, left = merged.min_row - 1, merged.min_col - 1
        if not start <= top < end or merged.min_row != merged.max_row:
            continue
        value = rows[top][left] if left < len(rows[top]) else None
        for column in range(left + 1, min(merged.max_col, len(rows[top]))):
            rows[top][column] = value


def _only_first(row: list[Any]) -> bool:
    return not _blank(row[0]) and all(_blank(cell) for cell in row[1:])


def read_table(book: Any) -> tuple[str, list[Cell]]:
    """The title and cells of one EPM table workbook; a layout it does not know raises ValueError."""
    sheet = book.worksheets[0]
    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    if not rows:
        raise ValueError("empty sheet")
    titles = []
    start = 0
    while start < len(rows) and _only_first(rows[start]):
        titles.append(_clean(rows[start][0]))
        start += 1
    title = " ".join(titles)
    if start < len(rows) and tuple(_clean(cell) for cell in rows[start][:3]) == LISTING_HEADER:
        return title, _listing(rows, start)
    end = start
    while end < len(rows) and not _only_first(rows[end]) and not any(
            isinstance(cell, (int, float)) and not isinstance(cell, bool) for cell in rows[end][1:]):
        end += 1
    _expand_merges(sheet, rows, start, end)
    header = rows[start:end]
    if not header or not any(_clean(row[0]) in STUBS for row in header):
        raise ValueError("no known stub header")
    width = max(len(row) for row in rows)
    labels = []
    for column in range(width):
        parts = []
        for row in header:
            part = _clean(row[column]) if column < len(row) else ""
            if part and (not parts or parts[-1] != part):
                parts.append(part)
        labels.append(" / ".join(parts))
    stubs = 2 if len(labels) > 1 and labels[1] in SECOND_STUBS else 1
    cells: list[Cell] = []
    section = ""
    for row in rows[end:]:
        if all(_blank(cell) for cell in row):
            continue
        if _only_first(row):
            text = _clean(row[0])
            if len(text) > 60 or "\n" in str(row[0]):
                break                                   # the notes under the table
            section = text
            continue
        stub = " | ".join(_clean(row[index]).lstrip(". ").strip() for index in range(stubs))
        label = f"{section} | {stub}" if section else stub
        period = _period(section, row[0])
        for column in range(stubs, len(row)):
            if _blank(row[column]) or not labels[column]:
                continue
            month = period if period and len(period) == 7 else _month_of(labels[column])
            cells.append(Cell(label, labels[column], _cell(row[column]), period, month))
    return title, cells


def _period(section: str, first: Any) -> str | None:
    """"2014" for an annual row, "2024-03" for a month row under "Year 2024", else None."""
    if section in ("Annual Totals", "Annual Data") and isinstance(first, int):
        return str(first)
    year = re.fullmatch(r"Year (\d{4})", section)
    name = _clean(first).lower()
    if year and name in MONTHS:
        return f"{year.group(1)}-{MONTHS.index(name) + 1:02d}"
    return None


def _listing(rows: list[list[Any]], start: int) -> list[Cell]:
    header = [_clean(cell) for cell in rows[start]]
    cells = []
    for row in rows[start + 1:]:
        if all(_blank(cell) for cell in row):
            continue
        if _only_first(row):
            break                                       # the notes
        listed = {name: _cell(row[index]) for index, name in enumerate(header)
                  if name and index < len(row) and not _blank(row[index])}
        year, month = row[0], row[1]
        if not isinstance(year, int):
            raise TypeError(f"listing row without a year: {row[:3]}")
        # A planned unit years ahead may have a year and no month.
        observed = f"{year}-{month:02d}" if isinstance(month, int) else None
        label = f"{observed or year}:{listed.get('Plant ID', '')}:{listed.get('Generator ID', '')}"
        cells.append(Cell(label, None, None, observed or str(year), observed, listed))
    return cells


class EiaElectricityEpmAdapter:
    """Read each selected issue's table ZIP and emit one Record per scoped cell or listed row."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.issues = [parse_issue(name) for name in self.selection["issues"]]
        self.fallback = self.selection.get("release_day_fallback")
        if not self.issues:
            raise ValueError("a selection names at least one issue")
        if self.fallback not in (None, FALLBACK):
            raise ValueError(f"release_day_fallback must be {FALLBACK!r}")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root,
                               discovery_cursor=max(self.issues, key=lambda issue: issue.month).name)
        released: dict[str, tuple[date, str | None, str]] = {}      # issue month -> evidence
        for filename in self.selection.get("pages", []):
            try:
                capture = recorder.load(filename)
                stated = page_release(capture.path.read_bytes().decode("utf-8", errors="replace"))
            except (OSError, ValueError) as error:
                recorder.gap(filename, f"page_unavailable:{type(error).__name__}")
                continue
            if stated is None:
                recorder.gap(capture.locator, "no_release_date_on_page")
                continue
            data_month, day = stated
            released.setdefault(f"{day.year}-{day.month:02d}", (day, data_month, capture.url))
        counts: dict[str, int] = {}
        for issue in self.issues:
            timing = self._timing(recorder, issue, released.get(issue.month))
            if timing is None:
                continue
            try:
                capture = recorder.load(zip_file(issue.name))
                archive = zipfile.ZipFile(capture.path)
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                recorder.gap(zip_file(issue.name), f"capture_unavailable:{type(error).__name__}",
                             vintage_range=(issue.month, issue.month))
                continue
            with archive:
                members = sorted(name for name in archive.namelist() if SCOPE.fullmatch(Path(name).name))
                if not members:
                    recorder.gap(capture.locator, "no_scoped_tables", vintage_range=(issue.month, issue.month))
                for member in members:
                    counts[table_id(member)] = counts.get(table_id(member), 0)
                    try:
                        book = openpyxl.load_workbook(io.BytesIO(archive.read(member)), data_only=True)
                        title, cells = read_table(book)
                    except (ValueError, TypeError, KeyError, IndexError, zipfile.BadZipFile) as error:
                        recorder.gap(f"{capture.locator}#{member}", f"layout_unrecognised:{error}",
                                     vintage_range=(issue.month, issue.month))
                        continue
                    seen: dict[str, int] = {}
                    for cell in cells:
                        key = f"{cell.row}::{cell.column}"
                        seen[key] = seen.get(key, 0) + 1
                        recorder.record(cell_record(issue, table_id(member), title, cell, seen[key],
                                                    member, timing, capture))
                        counts[table_id(member)] += 1
        return recorder.finish(extras={"records_by_table": dict(sorted(counts.items()))})

    def _timing(self, recorder: RunRecorder, issue: Issue,
                evidence: tuple[date, str | None, str] | None) -> tuple[datetime, AvailabilityEvidence,
                                                                        str | None, str | None] | None:
        """(available_at, evidence, data month, flag) of an issue; None (a Gap) when no copy dates
        it and the selection does not allow the development fallback."""
        if evidence is not None:
            day, data_month, url = evidence
            return end_of_day(day, ZONE), AvailabilityEvidence(
                "day", "source_declared_time", f"{url}#release_date={day.isoformat()}", ZONE), data_month, None
        recorder.gap(zip_file(issue.name), "release_day_unknown", vintage_range=(issue.month, issue.month))
        if self.fallback != FALLBACK:
            return None
        year, month = (int(part) for part in issue.month.split("-"))
        return end_of_month(year, month, ZONE), AvailabilityEvidence(
            "month", "source_declared_time", f"{PAGE_URL}archive/{zip_file(issue.name)}#issue_month={issue.month}",
            ZONE), None, "release_day_from_issue_month"


def cell_record(issue: Issue, table: str, title: str, cell: Cell, occurrence: int, member: str,
                timing: tuple[datetime, AvailabilityEvidence, str | None, str | None], capture: Any) -> Record:
    available, evidence, data_month, flag = timing
    logical = f"{table}:{cell.row}" + (f":{cell.column}" if cell.column is not None else "")
    logical += f"#{occurrence}" if occurrence > 1 else ""
    provenance = capture.as_provenance()
    provenance["member"] = member
    return Record(
        record_id=f"{SOURCE_ID}:{logical}:{issue.month}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=logical, vintage_key=issue.month, native_order=issue.month,
        available_at=available, availability=evidence,
        payload_kind="listed_unit" if cell.listed is not None else "table_cell",
        payload={"table": table, "table_title": title, "row": cell.row, "column": cell.column,
                 "value": cell.value, "period": cell.period, "observed_month": cell.observed_month,
                 "issue_month": issue.month, "data_month": data_month, "listed": cell.listed,
                 "flag": flag},
        provenance=provenance, license_tag=LICENSE_TAG,
    )
