"""EIA Short-Term Energy Outlook tables from each monthly issue's Excel file (see README.md).

One Record per series and month as printed in one issue (``<mon><yy>_base.xlsx``): the issue's
history and its forecast (``kind`` ``value`` through the issue's last historical month,
``forecast`` after it). A series printed in several tables of one issue is one Record. A selection
names issues by their file code; the capture of the STEO page whose archive table lists each
issue and its correction notice; the Wayback copies of EIA's STEO home page whose "Release Date"
line dates the issues; and the Wayback copies of reposted workbooks:

    {"issues": ["dec24", "jan25"], "outlook": "steo-outlook.html",
     "pages": ["wayback/20250131182512/steo.html"], "copies": [], "tables": ["2tab"]}

An issue is visible on its release day at 12:15 New York. An issue with a correction notice
whose workbook was saved after its release was reposted: EIA overwrote the file, so today's file
is the repost, visible from the time the notice states, and the first print is read from a
Wayback copy saved before the release, or is a Gap. Every sheet must have the known template
(years in row 3, month names in row 4); anything else is a Gap, never guessed.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.calendar import federal_holidays
from worldreset.adapters._eia.dnav import printed
from worldreset.adapters._eia.wpsr import text_of
from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "eia-steo"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-steo-v3"      # raise it whenever a parsing or time rule changes
# release_schedule.php: "The STEO is normally released between 12:00 pm (noon) and 12:15 pm".
RELEASE_TIME = time(12, 15)
SCHEDULE_URL = "https://www.eia.gov/outlooks/steo/release_schedule.php"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_ROW = re.compile(
    r"<td>\s*([A-Z][a-z]+) (\d{4})\s*</td>\s*<td>\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*</td>\s*"
    r"<td>\s*<a[^>]*href=\"archives/([a-z]{3}\d{2})\.pdf\".*?</tr>", re.DOTALL)
_NOTICE = re.compile(r"notice_data_(\d{2})_(\d{2})_(\d{4})\.php")
# "Release Date: May 12, 2020", "Release Date: Sept. 8, 2021", "Release Date: Jan. 14, 2025".
_RELEASE = re.compile(r"Release Date:\s*([A-Z][a-z]+)\.? (\d{1,2}), (\d{4})")
_MONTH_YEAR = re.compile(r"([A-Z][a-z]+) (\d{4})")
# The repost time a correction notice states, in the sentence that says so: "We reposted the
# June STEO on Thursday, June 27, at 1:30 p.m.", "EIA corrected the data tables at approximately
# 5:00 p.m.", "we reposted the May STEO at 2pm".
_REPOSTED_AT = re.compile(r"(?:reposted|corrected)\b[^.]*?\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s*m\b",
                          re.IGNORECASE)
_PARENTHESES = re.compile(r"\(([^()]+)\)")
# A unit names a scale, money, an amount or an index ("million barrels per day", "cents per
# kilowatthour", "Index, 2017=100", "kWh"); other parentheses are footnote markers ("Gasoline
# Regular Grade (b)") or name a place or a scope ("Texas (ERCOT)", "Propylene (refinery-grade)",
# "U.S. (50 States)"). "Iindex" is EIA's own typo (9btab).
_UNIT_WORD = re.compile(r"\b(?:thousands?|millions?|billions?|trillions?|quadrillion|dollars|cents|percent"
                        r"|i?index|gigawatts|megawatts|kwh|mmb|mmst|tons|btu)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Issue:
    code: str                 # "jan25"
    month: str                # "2025-01"
    release: date             # the archive table's "Release Date"
    notice: date | None       # the day of its correction notice, if the table links one


def base_file(code: str) -> str:
    return f"{code}_base.xlsx"


def notice_file(day: date) -> str:
    return f"notice_data_{day:%m_%d_%Y}.php"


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


def page_release(page_html: str) -> date | None:
    """The release day a copy of EIA's STEO home page states for the issue it shows, or None."""
    found = _RELEASE.search(text_of(page_html))
    if found is None:
        return None
    return date(int(found.group(3)), MONTHS.index(found.group(1)[:3]) + 1, int(found.group(2)))


def schedule_day(month: str) -> date:
    """The release day EIA's schedule rule gives an issue month (release_schedule.php): "the first
    Tuesday following the first Thursday of each month"; "If a Federal holiday falls on the Monday
    before the normal release date the release is delayed until Wednesday"."""
    first = date(int(month[:4]), int(month[5:]), 1)
    tuesday = first + timedelta((3 - first.weekday()) % 7 + 5)
    return tuesday + timedelta(1) if tuesday - timedelta(1) in federal_holidays(tuesday.year) else tuesday


def release_day(issue: Issue, stated: date | None) -> date:
    """The day a copy of EIA's STEO page states, which wins over the archive table (the table
    lists May 2020 a day early and November 2017 a week late); without a copy, the later of the
    table's day and the schedule rule's."""
    return stated if stated is not None else max(issue.release, schedule_day(issue.month))


def saved_at(book: Any) -> datetime:
    """When the workbook was last saved: ``docProps/core.xml``'s modified time, in UTC. It is in
    the bytes themselves and equals the HTTP Last-Modified of today's files."""
    return book.properties.modified.replace(tzinfo=UTC)


def reposted_at(notice_day: date, notice_html: str, url: str) -> tuple[datetime, AvailabilityEvidence]:
    """When a correction notice says the issue was reposted: the time it states, on the notice's
    day; the end of that day when it states none ("the morning of February 8")."""
    found = _REPOSTED_AT.search(text_of(notice_html))
    if found is None:
        return end_of_day(notice_day, ZONE), AvailabilityEvidence(
            "day", "source_declared_time", f"{url}#notice_day={notice_day.isoformat()}", ZONE)
    clock = time(int(found.group(1)) % 12 + (12 if found.group(3).lower() == "p" else 0), int(found.group(2) or 0))
    return at_local(notice_day, clock, ZONE), AvailabilityEvidence(
        "exact", "source_declared_time", f"{url}#reposted_at={notice_day.isoformat()}T{clock:%H:%M}")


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


def _history_end(book: Any) -> tuple[str, bool] | None:
    """The issue's last history month, and whether it was derived from the Forecast Month.

    From July 2017 the Dates sheet states it ("Last Historical Month--- 202412"). The January to
    June 2017 template states only the issue's "Forecast Month -" ("March 2017"); in every later
    issue the last historical month is the month before the forecast month, so those issues take
    that month. None when the sheet states neither.
    """
    if "Dates" not in book.sheetnames:
        return None
    lines = {}
    for row in book["Dates"].iter_rows(values_only=True):
        if row and isinstance(row[0], str):
            lines.setdefault(row[0].split("-")[0].strip(), [cell for cell in row[1:] if cell is not None])
    if last := lines.get("Last Historical Month"):
        return f"{int(last[0]) // 100}-{int(last[0]) % 100:02d}", False
    if forecast := lines.get("Forecast Month"):
        name, year = _MONTH_YEAR.fullmatch(forecast[0].strip()).groups()
        number = MONTHS.index(name[:3])        # the month before, 1-based
        return (f"{int(year) - 1}-12" if number == 0 else f"{year}-{number:02d}"), True
    return None


def _unit(text: str) -> str | None:
    """The last unit in parentheses in a table title, heading or label: "Crude Oil (dollars per
    barrel)", "Table 3b. Non-OPEC ... Production (million barrels per day)", "Table 7d part 1. ...
    (billion kilowatthours), continues on Table 7d part 2"."""
    units = [inside for inside in _PARENTHESES.findall(text) if _UNIT_WORD.search(inside)]
    return units[-1] if units else None


class EiaSteoAdapter:
    """Read each selected issue's workbook and emit one Record per printed monthly value."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.codes = list(self.selection["issues"])
        self.tables = self.selection.get("tables")
        if not self.codes:
            raise ValueError("a selection names at least one issue")
        self.copies: dict[str, list[str]] = defaultdict(list)       # issue code -> Wayback copies
        for name in self.selection.get("copies", []):
            self.copies[Path(name).name.removesuffix("_base.xlsx")].append(name)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.codes[-1])
        try:
            outlook = recorder.load(self.selection["outlook"])
        except (OSError, ValueError) as error:
            recorder.gap(self.selection["outlook"], f"archive_table_unavailable:{type(error).__name__}")
            return recorder.finish()
        listed = archive_issues(outlook.path.read_text(encoding="utf-8", errors="replace"))
        stated = self._stated_release_days(recorder)
        reposts, undated, skipped = [], [], 0
        for code in self.codes:
            issue = listed.get(code)
            if issue is None:
                recorder.gap(code, "issue_not_listed")
                continue
            names = [base_file(code)] + ([notice_file(issue.notice)] if issue.notice else [])
            captures = {}
            for name in names:
                try:
                    captures[name] = recorder.load(name)
                except (OSError, ValueError) as error:
                    recorder.gap(name, f"capture_unavailable:{type(error).__name__}",
                                 vintage_range=(issue.month, issue.month))
            if len(captures) < len(names):
                continue
            capture = captures[base_file(code)]
            try:
                book = openpyxl.load_workbook(capture.path, read_only=True, data_only=True)
            except (ValueError, KeyError) as error:
                recorder.gap(capture.locator, f"capture_unavailable:{type(error).__name__}",
                             vintage_range=(issue.month, issue.month))
                continue
            stated_day, page_url = stated.get(issue.month, (None, None))
            day = release_day(issue, stated_day)
            if page_url is None:
                undated.append(code)
            release = at_local(day, RELEASE_TIME, ZONE)
            evidence = AvailabilityEvidence("exact", "source_declared_time", (
                f"{page_url}#release_date={day.isoformat()}" if page_url is not None
                else f"{outlook.url}#release_date={day.isoformat()}" if day == issue.release
                else f"{SCHEDULE_URL}#schedule_day={day.isoformat()}"))
            try:
                if issue.notice is None or saved_at(book) <= release:
                    # Not replaced after its release: the bytes EIA released, notice or not.
                    skipped += self._read(recorder, issue, book, capture, "original", release, evidence)
                    continue
                reposts.append(code)
                original = self._original(recorder, issue, release)
                if original is None:
                    recorder.gap(capture.locator, "original_before_repost_not_captured",
                                 vintage_range=(issue.month, issue.month))
                else:
                    try:
                        skipped += self._read(recorder, issue, original[1], original[0], "original",
                                              release, evidence)
                    finally:
                        original[1].close()
                notice = captures[notice_file(issue.notice)]
                skipped += self._read(recorder, issue, book, capture, "repost", *reposted_at(
                    issue.notice, notice.path.read_text(encoding="utf-8", errors="replace"), notice.url))
            finally:
                book.close()
        return recorder.finish(extras={"reposted_issues": reposts, "release_day_without_page": undated,
                                       "rows_without_values": skipped})

    def _stated_release_days(self, recorder: RunRecorder) -> dict[str, tuple[date, str]]:
        """Issue month -> (release day, copy URL) from the selected copies of EIA's STEO page. Each
        copy states the day of the issue it shows, which EIA always releases in its own month; a
        copy taken before a release shows the previous issue and dates that one."""
        stated: dict[str, tuple[date, str]] = {}
        for filename in self.selection.get("pages", []):
            try:
                capture = recorder.load(filename)
            except (OSError, ValueError) as error:
                recorder.gap(filename, f"capture_unavailable:{type(error).__name__}")
                continue
            day = page_release(capture.path.read_text(encoding="utf-8", errors="replace"))
            if day is None:
                recorder.gap(capture.locator, "no_release_date_on_page")
                continue
            month = f"{day:%Y-%m}"
            if month not in stated or day > stated[month][0]:      # copies never disagreed; the later day if they do
                stated[month] = (day, capture.url)
        return stated

    def _original(self, recorder: RunRecorder, issue: Issue,
                  release: datetime) -> tuple[CapturedArtifact, Any] | None:
        """The earliest Wayback copy of a reposted issue's workbook that was saved before the
        release: the first print. None when no such copy was captured."""
        for name in sorted(self.copies[issue.code]):
            try:
                capture = recorder.load(name)
                book = openpyxl.load_workbook(capture.path, read_only=True, data_only=True)
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(name, f"capture_unavailable:{type(error).__name__}",
                             vintage_range=(issue.month, issue.month))
                continue
            if saved_at(book) < release:
                return capture, book
            book.close()
        return None

    def _read(self, recorder: RunRecorder, issue: Issue, book: Any, capture: CapturedArtifact,
              post: str, available: datetime, evidence: AvailabilityEvidence) -> int:
        """Emit one workbook's values as the ``post`` ("original" or "repost") of its issue; return
        how many rows had a series code but no value."""
        history = _history_end(book)
        if history is None:
            recorder.gap(capture.locator, "no_last_historical_month", vintage_range=(issue.month, issue.month))
            return 0
        history_end, from_forecast_month = history
        provenance = capture.as_provenance() | ({"kind_from": "forecast_month"} if from_forecast_month else {})
        vintage = issue.month if post == "original" else f"{issue.month}+repost"
        # A series printed in two tables (COPRPUS in 1tab and 4atab) or twice in one (papr_world in
        # 3atab) is one Record; the copies agreed in every workbook checked, 2017-2026.
        copies = recorder.native_copies()
        tables: dict[str, list[str]] = defaultdict(list)
        skipped = 0
        for sheet in book.sheetnames:
            if not sheet.endswith("tab") or (self.tables is not None and sheet not in self.tables):
                continue
            rows = list(book[sheet].iter_rows(values_only=True))
            try:
                columns = _month_columns(rows[2], rows[3])
            except (IndexError, ValueError) as error:
                recorder.gap(f"{capture.locator}#{sheet}", f"layout_unrecognised:{error}")
                continue
            title = " ".join(str(rows[0][1] or "").split())
            # Most tables state their unit in the title; a heading or a label with its own unit
            # overrides it, for the rows under the heading or for that row.
            heading, unit_heading = "", _unit(title)
            for row in rows[4:]:
                # Column A holds the series code as EIA prints it: WTIPUUS, MGRARUS_$, papr_world, papr_CA.
                code = row[0].strip() if isinstance(row[0], str) else ""
                label = " ".join(str(row[1] or "").split())
                if not code:
                    heading, unit_heading = label or heading, _unit(label) or unit_heading
                    continue
                values = [(month, row[index]) for index, month in columns if index < len(row)
                          and isinstance(row[index], (int, float)) and not isinstance(row[index], bool)]
                if not values:
                    skipped += 1
                    continue
                # Table 1 prints the unit as the row's label, under a heading naming the series.
                name = heading if label.startswith("(") else label
                unit = _unit(label) or unit_heading
                for month, number in values:
                    identity, value = f"{capture.locator}#{code}:{month}", printed(number)
                    copies.add(identity, value, (code, month, value, name, unit, title))
                    if sheet not in tables[identity]:
                        tables[identity].append(sheet)
        for code, month, value, name, unit, title in copies.kept():
            logical = f"{code}:{month}"
            recorder.record(Record(
                record_id=f"{SOURCE_ID}:{logical}:{vintage}", source_id=SOURCE_ID, archetype=ARCHETYPE,
                logical_key=logical, vintage_key=vintage, native_order=vintage,
                available_at=available, availability=evidence,
                # The kind decides the row's vertical (SPEC: forecasts for a projection).
                payload_kind="history" if month <= history_end else "forecast",
                payload={"series": code, "name": name, "observed_month": month, "issue_month": issue.month,
                         "post": post, "value": value, "unit": unit,
                         "kind": "value" if month <= history_end else "forecast",
                         "table": " ".join(tables[f"{capture.locator}#{logical}"]), "table_title": title},
                provenance=provenance, license_tag=LICENSE_TAG,
            ))
        return skipped
