"""EIA Short-Term Energy Outlook tables from each monthly issue's Excel file (see README.md).

One Record per table, series and month as printed in one issue (``<mon><yy>_base.xlsx``): the
issue's history and its forecast (``kind`` ``value`` up to the issue's last historical month,
``forecast`` after it). A selection names issues by their file code and the capture of the STEO
page whose archive table lists each issue's release date and correction notice:

    {"issues": ["dec24", "jan25"], "outlook": "steo-outlook.html", "tables": ["2tab"]}

An issue is visible on its release day at 12:15 New York. An issue with a correction notice was
reposted: today's file is the repost, so its Records open at the end of the notice's day (flag
``repost_after_correction_notice``) and the original is a Gap until a Wayback copy of it is
captured. Every sheet must have the known template (years in row 3, month names in row 4);
anything else is a Gap, never guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.dnav import printed
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "eia-steo"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-steo-v1"      # raise it whenever a parsing or time rule changes
RELEASE_TIME = time(12, 15)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_ROW = re.compile(
    r"<td>\s*([A-Z][a-z]+) (\d{4})\s*</td>\s*<td>\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*</td>\s*"
    r"<td>\s*<a[^>]*href=\"archives/([a-z]{3}\d{2})\.pdf\".*?</tr>", re.DOTALL)
_NOTICE = re.compile(r"notice_data_(\d{2})_(\d{2})_(\d{4})\.php")
_UNIT = re.compile(r"\(([^()]+)\)\s*$")
_CODE = re.compile(r"[A-Z0-9_$]+")


@dataclass(frozen=True)
class Issue:
    code: str                 # "jan25"
    month: str                # "2025-01"
    release: date
    notice: date | None       # the day of its correction notice (a repost), if any


def base_file(code: str) -> str:
    return f"{code}_base.xlsx"


def archive_issues(outlook_html: str) -> dict[str, Issue]:
    """Every issue the STEO page's archive table lists, by file code."""
    out = {}
    for match in _ROW.finditer(outlook_html):
        name, year, month, day, release_year, code = match.groups()[:6]
        notice = _NOTICE.search(match.group(0))
        issue_month = f"{year}-{MONTHS.index(name[:3]) + 1:02d}"
        out[code] = Issue(code, issue_month, date(int(release_year), int(month), int(day)),
                          date(int(notice.group(3)), int(notice.group(1)), int(notice.group(2)))
                          if notice else None)
    return out


def _month_columns(years: tuple, months: tuple) -> list[tuple[int, str]]:
    """(column, "YYYY-MM") of each month column, from the year row and the month-name row."""
    columns, year = [], None
    for index in range(2, len(months)):
        if isinstance(years[index], (int, float)) and not isinstance(years[index], bool) and years[index]:
            year = int(years[index])
        label = months[index]
        if label in MONTHS:
            if year is None:
                raise ValueError("a month column before any year")
            columns.append((index, f"{year}-{MONTHS.index(label) + 1:02d}"))
        elif label not in (None, ""):
            raise ValueError(f"unexpected period header {label!r}")
    if not columns or len(columns) % 12:
        raise ValueError(f"{len(columns)} month columns")
    return columns


def _last_history_month(book: Any) -> str | None:
    """"Last Historical Month--- 202412" on the Dates sheet, as "2024-12"."""
    if "Dates" not in book.sheetnames:
        return None
    for row in book["Dates"].iter_rows(values_only=True):
        if row and isinstance(row[0], str) and row[0].startswith("Last Historical Month"):
            for cell in row[1:]:
                if isinstance(cell, (int, float)) and 190001 <= cell <= 299912:
                    return f"{int(cell) // 100}-{int(cell) % 100:02d}"
    return None


class EiaSteoAdapter:
    """Read each selected issue's workbook and emit one Record per printed monthly value."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.codes = list(self.selection["issues"])
        self.tables = self.selection.get("tables")
        if not self.codes:
            raise ValueError("a selection names at least one issue")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.codes[-1])
        try:
            outlook = recorder.load(self.selection["outlook"])
            listed = archive_issues(outlook.path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as error:
            recorder.gap(self.selection["outlook"], f"archive_table_unavailable:{type(error).__name__}")
            return recorder.finish()
        reposts = []
        for code in self.codes:
            issue = listed.get(code)
            if issue is None:
                recorder.gap(code, "issue_not_listed")
                continue
            if issue.notice is not None:
                reposts.append(code)
                recorder.gap(base_file(code), "original_before_repost_not_captured",
                             vintage_range=(issue.month, issue.month))
            try:
                capture = recorder.load(base_file(code))
                book = openpyxl.load_workbook(capture.path, read_only=True, data_only=True)
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(base_file(code), f"capture_unavailable:{type(error).__name__}")
                continue
            try:
                self._read_issue(recorder, issue, book, capture, outlook.url)
            finally:
                book.close()
        return recorder.finish(extras={"reposted_issues": reposts})

    def _read_issue(self, recorder: RunRecorder, issue: Issue, book: Any, capture: Any,
                    outlook_url: str) -> None:
        if issue.notice is None:
            available = at_local(issue.release, RELEASE_TIME, ZONE)
            evidence = AvailabilityEvidence("exact", "source_declared_time",
                                            f"{outlook_url}#release_date={issue.release.isoformat()}")
        else:
            available = end_of_day(issue.notice, ZONE)
            evidence = AvailabilityEvidence(
                "day", "source_declared_time",
                f"{outlook_url}#correction_notice={issue.notice.isoformat()}", ZONE)
        history = _last_history_month(book)
        if history is None:
            recorder.gap(capture.locator, "no_last_historical_month")
            return
        for sheet in book.sheetnames:
            if not sheet.endswith("tab") or (self.tables is not None and sheet not in self.tables):
                continue
            rows = list(book[sheet].iter_rows(values_only=True))
            try:
                columns = _month_columns(rows[2], rows[3])
            except (IndexError, ValueError) as error:
                recorder.gap(f"{capture.locator}#{sheet}", f"layout_unrecognised:{error}")
                continue
            title = " ".join(str(rows[0][1] or "").split()) if rows and len(rows[0]) > 1 else sheet
            section_unit = None
            seen: dict[str, int] = {}
            for row in rows[4:]:
                code = row[0].strip() if isinstance(row[0], str) else ""
                label = " ".join(str(row[1] or "").split()) if len(row) > 1 else ""
                if not code:
                    found = _UNIT.search(label)
                    section_unit = found.group(1) if found else section_unit
                    continue
                if not _CODE.fullmatch(code):
                    continue
                found = _UNIT.search(label)
                unit = found.group(1) if found else section_unit
                seen[code] = seen.get(code, 0) + 1          # a code printed twice in one table
                key = code if seen[code] == 1 else f"{code}#{seen[code]}"
                for index, month in columns:
                    value = row[index] if index < len(row) else None
                    if not isinstance(value, (int, float)) or isinstance(value, bool):
                        continue
                    recorder.record(value_record(issue, sheet, title, key, code, label, month,
                                                 printed(value), unit, history, available,
                                                 evidence, capture))


def value_record(issue: Issue, sheet: str, title: str, key: str, code: str, label: str, month: str,
                 value: str, unit: str | None, history: str, available: datetime,
                 evidence: AvailabilityEvidence, capture: Any) -> Record:
    logical = f"{sheet}:{key}:{month}"
    return Record(
        record_id=f"{SOURCE_ID}:{logical}:{issue.month}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=logical, vintage_key=issue.month, native_order=issue.month,
        available_at=available, availability=evidence, payload_kind="monthly_value",
        payload={"table": sheet, "table_title": title, "series": code, "name": label,
                 "month": month, "issue_month": issue.month, "value": value, "unit": unit,
                 "kind": "value" if month <= history else "forecast",
                 "flag": "repost_after_correction_notice" if issue.notice else None},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
    )
