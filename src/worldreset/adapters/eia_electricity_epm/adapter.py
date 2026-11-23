"""EIA Electric Power Monthly tables from each issue's table ZIP (see README.md).

One Record per printed cell (row x column) of a matrix table in one issue, or per listed row of a
listing table (6.3-6.6: generating units added, retired or planned). The first version reads only
the tables the questions use (``SCOPE``). A selection names the issues by their archive name (the
month EIA planned to release them in) and the copies of the EPM page whose "Data for" and
"Release Date" lines date them:

    {"issues": ["september2026", "october2026"],
     "pages": ["page/live-20261107/monthly.html", "wayback/20260930000340/monthly.html"]}

Under the raw root each issue is ``<name>.zip`` holding ``Table_<n>_<nn>[_<X>].xlsx`` files. An
issue is visible at the end of its release day in New York, the day a page copy states for the
issue's data month (two months before its name: "Data for August 2026 Release Date: October 23,
2026" dates october2026). An issue no copy dates is a Gap and has no Records. A table EIA wrote
after the release day (a re-issue: the ZIP member's own date is later) replaced the first print,
which is a Gap; it opens at the end of the latest of three days: the day EIA wrote it, the day the
archive ZIP went up (its ``Last-Modified``, saved beside the ZIP as ``<name>.zip.last-modified``)
and the day of EIA's revision notice for the issue (``REVISED``; the notice page is the
selection's ``notice`` capture). A member's date is only when EIA wrote the file: september2022's
6.5 was written on 2022-09-28 but went up on 09-29 and was announced on 09-30.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import openpyxl

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.dnav import printed
from worldreset.adapters._eia.wpsr import text_of
from worldreset.adapters.eia_electricity_epm.layouts import ALIASES, HEADERS
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Snapshot, tombstone
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "eia-electricity-epm"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-electricity-epm-v3"      # raise it whenever a parsing or time rule changes
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
          "october", "november", "december"]
# EPM prints September as "Sept" in its period rows.
_MONTH_NUMBER = {name: number for number, name in enumerate(MONTHS, 1)} | {"sept": 9}
_MONTH_NAME = "|".join(_MONTH_NUMBER)
# The first version's scope (plan review, 2026-10-28): prices (5.3, 5.6.A/B), sales (5.4.A/B), generation by source
# (1.1), capacity additions and retirements (every 6.x table).
SCOPE = re.compile(r"Table_(1_01|5_03|5_04_[AB]|5_06_[AB]|6_\d{2}(?:_[A-Z])?)\.xlsx", re.IGNORECASE)
LISTING_HEADER = ("Year", "Month", "Entity ID")
SECOND_STUBS = {"Capacity Source"}
# Planned additions and retirements: a unit's planned month moves from issue to issue.
PLANNED = {"6.5", "6.6"}
# Table 6.1's columns relative to the issue's data month M: the first and last month of each
# one's window as offsets from M (None: January of M's year).
WINDOWS = {"Current Month": (0, 0), "Year to Date": (None, 0), "Past 12 Months": (-11, 0),
           "Next Month": (1, 1), "Next 12 Months": (1, 12), "At End of Next Month": (1, 1),
           "At End of Next 12 Months": (12, 12)}
# EIA's revision notices (https://www.eia.gov/electricity/monthly/includes/revision-notice.php)
# for issues whose scoped tables were rewritten after release, by issue: the notice's day.
# june2017's notice (April 2017 small scale solar, Tables 1.1, 6.1, 6.1.A/B, 6.2.B) carries no
# date; the EPM page then printed "Re-release date: June 29, 2017". july2017: 1.1, 6.1, 6.1.A/B,
# 6.2.A-C, 6.3, 6.5-6.7.B; march2020: 6.7.A-C; may2026: 5.6.A/B (dated June 3, members written
# June 2). october2017 (coal tables; every member rewritten 10-27, the ZIP up 10-30) and
# september2022 (coal tables; 6.5 rewritten with them on 09-28, the ZIP up 09-29) name no scoped
# table, but their scoped tables were rewritten and went up with the notice.
REVISED = {"june2017": date(2017, 6, 29), "july2017": date(2017, 7, 31),
           "october2017": date(2017, 10, 30), "march2020": date(2020, 4, 2),
           "september2022": date(2022, 9, 30), "may2026": date(2026, 6, 3)}
_NAME = re.compile(r"([a-z]+)(\d{4})")
_DATA_FOR = re.compile(rf"Data for ({_MONTH_NAME}) (\d{{4}})", re.IGNORECASE)
# "Release Date:" (2017-2018, 2020-) or "Release date:" (2019-2020); never "Next Release Date:"
# or "Re-release date:".
_RELEASE = re.compile(rf"(?<!Next )(?<!-)Release Date:\s*({_MONTH_NAME})\.? (\d{{1,2}}), (\d{{4}})",
                      re.IGNORECASE)
_MONTH_YEAR = re.compile(rf"\b({_MONTH_NAME}) (\d{{4}})\b", re.IGNORECASE)
_ALIAS = {(table, old): new for table, renamed in ALIASES.items() for old, new in renamed.items()}
PAGE_URL = "https://www.eia.gov/electricity/monthly/"


def shift(month: str, by: int) -> str:
    """"2026-08" shifted by ``by`` months."""
    year, number = (int(part) for part in month.split("-"))
    index = year * 12 + number - 1 + by
    return f"{index // 12}-{index % 12 + 1:02d}"


def _month(name: str, year: str) -> str:
    return f"{year}-{_MONTH_NUMBER[name.lower()]:02d}"


def _month_name(month: str) -> str:
    """"2026-08" -> "August 2026"."""
    return f"{MONTHS[int(month[5:]) - 1].capitalize()} {month[:4]}"


@dataclass(frozen=True)
class Issue:
    name: str             # "october2026": the month EIA planned it for
    month: str            # "2026-10"
    data_month: str       # "2026-08": two months earlier, the month its tables run to


def parse_issue(name: str) -> Issue:
    match = _NAME.fullmatch(name)
    if not match or match.group(1) not in MONTHS:
        raise ValueError(f"not an issue name: {name!r}")
    month = _month(match.group(1), match.group(2))
    return Issue(name, month, shift(month, -2))


def zip_file(name: str) -> str:
    return f"{name}.zip"


def page_release(page_html: str) -> tuple[str, date] | None:
    """The data month ("2026-08") and release day a copy of the EPM page states, or None."""
    text = text_of(page_html)
    data, released = _DATA_FOR.search(text), _RELEASE.search(text)
    if not data or not released:
        return None
    day = date(int(released.group(3)), _MONTH_NUMBER[released.group(1).lower()], int(released.group(2)))
    return _month(data.group(1), data.group(2)), day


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


def _masked(label: str) -> str:
    return _MONTH_YEAR.sub("<M>", label)


def _canonical(table: str, text: str) -> str:
    """A label, row or section under the name EIA prints now (``layouts.ALIASES``)."""
    renamed = _ALIAS.get((table, _masked(text)))
    if renamed is None:
        return text
    for found in _MONTH_YEAR.finditer(text):
        renamed = renamed.replace("<M>", found.group(0), 1)
    return renamed


def _window(label: str, data_month: str) -> str:
    """A 6.1 column relative to the data month, with its window named: "... / Current Month
    (August 2026)", "... / Past 12 Months (September 2025 to August 2026)"."""
    window = WINDOWS.get(label.rsplit(" / ", 1)[-1])
    if window is None:
        return label
    first, last = window
    end = shift(data_month, last)
    start = f"{data_month[:4]}-01" if first is None else shift(data_month, first)
    span = _month_name(end) if start == end else f"{_month_name(start)} to {_month_name(end)}"
    return f"{label} ({span})"


def _month_of(label: str) -> str | None:
    """The month a column label names ("Residential / November 2024" -> "2024-11"); for a window
    ("August 2026 YTD", "September 2025 to August 2026") its last month."""
    found = list(_MONTH_YEAR.finditer(label))
    return _month(found[-1].group(1), found[-1].group(2)) if found else None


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


def _check_header(table: str, labels: list[str]) -> None:
    """Raise ValueError unless the labels are one of the table's known layouts (``HEADERS``)."""
    printed_labels = {_masked(label) for label in labels if label}
    known = [set(era) for era in HEADERS.get(table, ())]
    if printed_labels not in known:
        latest = known[-1] if known else set()
        raise ValueError(f"unknown header: new {sorted(printed_labels - latest)}, "
                         f"missing {sorted(latest - printed_labels)}")


def read_table(book: Any, table: str, data_month: str) -> tuple[str, list[Cell]]:
    """The title and cells of one EPM table workbook of an issue with that data month; a layout
    the reader does not know raises ValueError."""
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
        _check_header(table, [_clean(cell) for cell in rows[start]])
        return title, _listing(rows, start, table)
    end = start
    while end < len(rows) and not _only_first(rows[end]) and not any(
            isinstance(cell, (int, float)) and not isinstance(cell, bool) for cell in rows[end][1:]):
        end += 1
    _expand_merges(sheet, rows, start, end)
    header = rows[start:end]
    width = max(len(row) for row in rows)
    labels = []
    for column in range(width):
        parts = []
        for row in header:
            part = _clean(row[column]) if column < len(row) else ""
            if part and (not parts or parts[-1] != part):
                parts.append(part)
        labels.append(_canonical(table, " / ".join(parts)))
    _check_header(table, labels)
    labels = [_window(label, data_month) for label in labels]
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
            section = _canonical(table, text)
            if section == "Year to Date":               # 5.3, 1.1: January to the data month
                section = f"Year to Date through {MONTHS[int(data_month[5:]) - 1].capitalize()}"
            continue
        if re.fullmatch(r"Year \d{4}", section) and isinstance(row[0], int):
            # march2025's 6.1.B numbers its month rows; name them, so their keys continue.
            if not 1 <= row[0] <= 12:
                raise ValueError(f"month row {row[0]} under {section}")
            row = [MONTHS[row[0] - 1].capitalize(), *row[1:]]
        stub = _canonical(table, " | ".join(_clean(row[index]).lstrip(". ").strip() for index in range(stubs)))
        label = f"{section} | {stub}" if section else stub
        period, observed = _row_period(section, row[0], data_month)
        for column in range(stubs, len(row)):
            if _blank(row[column]) or not labels[column]:
                continue
            cells.append(Cell(label, labels[column], _cell(row[column]), period,
                              observed or _month_of(labels[column])))
    return title, cells


def _row_period(section: str, first: Any, data_month: str) -> tuple[str | None, str | None]:
    """(period, observed month) of a row: ("2014", None) for an annual row, ("2024-03",
    "2024-03") for a month row under "Year 2024", (None, "2025-08") for the 2025 row of a
    year-to-date or rolling 12-month section, whose window ends in the data month's month."""
    if section in ("Annual Totals", "Annual Data") and isinstance(first, int):
        return str(first), None
    year = re.fullmatch(r"Year (\d{4})", section)
    name = _clean(first).lower()
    if year and name in _MONTH_NUMBER:
        month = _month(name, year.group(1))
        return month, month
    if section.startswith(("Year to Date through ", "Rolling 12 Months Ending in ")) and isinstance(first, int):
        return None, f"{first}-{data_month[5:]}"
    return None, None


def _listing(rows: list[list[Any]], start: int, table: str) -> list[Cell]:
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
            # A layout problem: the reader raises ValueError for each, and only that becomes a Gap.
            raise ValueError(f"listing row without a year: {row[:3]}")  # noqa: TRY004
        # A planned unit years ahead may have a year and no month.
        observed = f"{year}-{month:02d}" if isinstance(month, int) else None
        unit = f"{listed['Plant ID']}:{listed['Generator ID']}"
        # A planned unit is keyed by itself, its month in the payload, so a moved plan is a
        # revision; 6.3/6.4 list one year's units, keyed by their month.
        label = unit if table in PLANNED else f"{observed or year}:{unit}"
        cells.append(Cell(label, None, None, observed or str(year), observed, listed))
    return cells


class EiaElectricityEpmAdapter:
    """Read each selected issue's table ZIP and emit one Record per scoped cell or listed row,
    and a tombstone for a planned unit an issue no longer lists."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        # In month order: a planned unit missing from an issue is gone since that issue.
        self.issues = sorted((parse_issue(name) for name in self.selection["issues"]), key=lambda i: i.month)
        if not self.issues:
            raise ValueError("a selection names at least one issue")
        if any(issue.name in REVISED for issue in self.issues) and "notice" not in self.selection:
            raise ValueError("a selection with a revised issue names the revision-notice page ('notice')")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.issues[-1].name)
        released = self._release_days(recorder)
        notice_url = self._notice_url(recorder)
        counts: dict[str, int] = {}
        listed: dict[str, set[str]] = {}       # planned table -> keys of its last complete listing
        for issue in self.issues:
            if issue.data_month not in released:
                recorder.gap(zip_file(issue.name), "release_day_unknown", vintage_range=(issue.month, issue.month))
                continue
            if issue.name in REVISED and notice_url is None:
                recorder.gap(zip_file(issue.name), "revision_notice_unavailable",
                             vintage_range=(issue.month, issue.month))
                continue
            try:
                capture = recorder.load(zip_file(issue.name))
                archive = zipfile.ZipFile(capture.path)
                uploaded = uploaded_day(recorder.load(last_modified_file(issue.name)))
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                recorder.gap(zip_file(issue.name), f"capture_unavailable:{type(error).__name__}",
                             vintage_range=(issue.month, issue.month))
                continue
            with archive:
                members = sorted((info for info in archive.infolist() if SCOPE.fullmatch(Path(info.filename).name)),
                                 key=lambda info: info.filename)
                if not members:
                    recorder.gap(capture.locator, "no_scoped_tables", vintage_range=(issue.month, issue.month))
                for member in members:
                    table = table_id(member.filename)
                    counts.setdefault(table, 0)
                    try:
                        book = openpyxl.load_workbook(io.BytesIO(archive.read(member)), data_only=True)
                        title, cells = read_table(book, table, issue.data_month)
                    except ValueError as error:
                        recorder.gap(f"{capture.locator}#{member.filename}", f"layout_unrecognised:{error}",
                                     vintage_range=(issue.month, issue.month))
                        continue
                    timing = _opening(issue, released[issue.data_month], member, capture.url, uploaded,
                                      notice_url)
                    available, evidence, reissued = timing
                    if reissued:
                        recorder.gap(f"{capture.locator}#{member.filename}", "first_print_before_revision_not_captured",
                                     vintage_range=(issue.month, issue.month))
                    provenance = capture.as_provenance() | {"member": member.filename}
                    seen: dict[str, int] = {}
                    keys = set()
                    for cell in cells:
                        key = f"{cell.row}::{cell.column}"
                        seen[key] = seen.get(key, 0) + 1
                        record = cell_record(issue, table, title, cell, seen[key], timing, provenance)
                        recorder.record(record)
                        keys.add(record.logical_key)
                    counts[table] += len(cells)
                    if table in PLANNED:
                        # A unit the previous complete listing held and this one does not is gone.
                        snapshot = Snapshot(issue.month, issue.month, available, evidence, provenance)
                        for gone in sorted(listed.get(table, set()) - keys):
                            recorder.record(tombstone(SOURCE_ID, ARCHETYPE, gone, snapshot, LICENSE_TAG,
                                                      payload={"issue_month": issue.month}))
                        listed[table] = keys
        return recorder.finish(extras={"records_by_table": dict(sorted(counts.items()))})

    def _notice_url(self, recorder: RunRecorder) -> str | None:
        """The URL of the revision-notice capture when a selected issue is in ``REVISED``; None
        when none is, or when it cannot be read (a Gap, and those issues are Gaps too)."""
        if not any(issue.name in REVISED for issue in self.issues):
            return None
        try:
            return recorder.load(self.selection["notice"]).url
        except (OSError, ValueError) as error:
            recorder.gap(self.selection["notice"], f"notice_unavailable:{type(error).__name__}")
            return None

    def _release_days(self, recorder: RunRecorder) -> dict[str, tuple[date, str]]:
        """Data month -> (release day, URL of the page copy stating it); where copies disagree,
        the later day."""
        released: dict[str, tuple[date, str]] = {}
        for filename in self.selection["pages"]:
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
            if data_month not in released or day > released[data_month][0]:
                released[data_month] = (day, capture.url)
        return released


def last_modified_file(name: str) -> str:
    """The capture of the archive ZIP's ``Last-Modified`` header, saved beside the ZIP."""
    return f"{zip_file(name)}.last-modified"


def uploaded_day(capture: Any) -> tuple[date, str]:
    """(New York day, reference) of the ZIP's ``Last-Modified``: when the archive copy went up."""
    header = capture.path.read_text(encoding="ascii").strip()
    day = parsedate_to_datetime(header).astimezone(ZoneInfo(ZONE)).date()
    return day, f"{capture.url}#last_modified={header.replace(' ', '%20')}"


def _opening(issue: Issue, release: tuple[date, str], member: zipfile.ZipInfo, zip_url: str,
             uploaded: tuple[date, str], notice_url: str | None) -> tuple[datetime, AvailabilityEvidence, str | None]:
    """(available_at, evidence, flag) of one table of an issue: the end of the issue's release
    day in New York; for a table EIA wrote on a later day (a re-issue), the end of the latest of
    the day it was written, the day the ZIP went up and the day of EIA's revision notice."""
    day, page_url = release
    # The ZIP member's date is EIA's local date; read as a New York day it is never early.
    written = date(*member.date_time[:3])
    if written <= day:
        return end_of_day(day, ZONE), AvailabilityEvidence(
            "day", "source_declared_time", f"{page_url}#release_date={day.isoformat()}", ZONE), None
    # On a tie the stated notice wins as the reference, then the upload, then the member date.
    candidates = [uploaded, (written, f"{zip_url}#member={member.filename}&written={written.isoformat()}")]
    noticed = REVISED.get(issue.name)
    if noticed is not None:
        candidates.insert(0, (noticed, f"{notice_url}#notice_date={noticed.isoformat()}"))
    opened, reference = max(candidates, key=lambda candidate: candidate[0])
    return end_of_day(opened, ZONE), AvailabilityEvidence(
        "day", "source_declared_time", reference, ZONE), "reissued_after_release"


def cell_record(issue: Issue, table: str, title: str, cell: Cell, occurrence: int,
                timing: tuple[datetime, AvailabilityEvidence, str | None], provenance: dict[str, Any]) -> Record:
    available, evidence, flag = timing
    logical = f"{table}:{cell.row}" + (f":{cell.column}" if cell.column is not None else "")
    # A label pair printed twice in one table (6.1's two "All Other" rows, a unit listed twice):
    # "~" appears in no EPM label or Generator ID ("#" does: GEN#1, Q#828).
    logical += f"~{occurrence}" if occurrence > 1 else ""
    return Record(
        record_id=f"{SOURCE_ID}:{logical}:{issue.month}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=logical, vintage_key=issue.month, native_order=issue.month,
        available_at=available, availability=evidence,
        payload_kind="listed_unit" if cell.listed is not None else "table_cell",
        payload={"table": table, "table_title": title, "row": cell.row, "column": cell.column,
                 "value": cell.value, "period": cell.period, "observed_month": cell.observed_month,
                 "issue_month": issue.month, "data_month": issue.data_month, "listed": cell.listed,
                 "flag": flag},
        provenance=dict(provenance), license_tag=LICENSE_TAG,
    )
