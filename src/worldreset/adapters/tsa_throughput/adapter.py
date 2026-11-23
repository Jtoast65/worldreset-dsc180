"""TSA checkpoint throughput: one Record per day and printed value (see README.md).

Every Wayback copy of TSA's page (two URLs over time) or of a year page is one table: a Date
column and one or more count columns. Each count cell becomes the day it counts (``day_counts``);
for each day of the selection, the copies are walked in capture order and a Record is emitted at
the first copy that shows the day and again at each copy that shows a different value. A day no
copy shows is a Gap.
"""

from __future__ import annotations

import html
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

SOURCE_ID = "tsa-throughput"
ARCHETYPE = "numeric_releases"
# v2: cells mapped by their column's year; versions walked per day in capture order (no
# tombstones); year pages; a Gap for every selected day no copy shows; copies dated by the
# capture the Archive served.
ADAPTER_VERSION = "tsa-throughput-v2"
LICENSE_TAG = "tsa:public-passenger-volumes:attribute-tsa"
# TSA's tables start with 2019 (the 2021 table's 2019 column); nothing earlier exists.
FIRST_DAY = date(2019, 1, 1)
WEEK_YEAR = 364        # 52 weeks: the same weekday one year earlier

_TABLE = re.compile(r"<table\b[^>]*>(.*?)</table>", re.IGNORECASE | re.DOTALL)
_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]+>")
_US_DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
_COUNT = re.compile(r"\d{1,3}(?:,\d{3})*")
# 2021: "2021 Traveler Throughput"; 2022-2024: "2022". The column holds that year's day.
_YEAR_HEADER = re.compile(r"(20\d\d)(?: Traveler Throughput)?")
# Headers that name no year: how many years before the row's own year the column counts.
# 2020: today and the same weekday one year earlier; 2025 on, and every year page: "Numbers".
_YEARS_BACK = {"Total Traveler Throughput": 0,
               "Total Traveler Throughput (1 Year Ago - Same Weekday)": 1,
               "Numbers": 0}


class UnreadableCopy(ValueError):
    """A copy whose table this Adapter cannot read cell by cell: a Gap, not Records."""


@dataclass(frozen=True)
class Selection:
    """The days the run accounts for, as ranges of ``first``..``last`` (both included)."""

    days: tuple[tuple[date, date], ...]

    def __contains__(self, day: date) -> bool:
        return any(first <= day <= last for first, last in self.days)

    def each_day(self) -> list[date]:
        return sorted({first + timedelta(days=offset) for first, last in self.days
                       for offset in range((last - first).days + 1)})


def parse_selection(selection: Mapping[str, Any]) -> Selection:
    """The selection's ``days``, checked once: ranges of ISO days, none before ``FIRST_DAY``."""
    days = tuple((date.fromisoformat(first), date.fromisoformat(last)) for first, last in selection["days"])
    for first, last in days:
        if not FIRST_DAY <= first <= last:
            raise ValueError(f"days {first}..{last}: ranges run forward from {FIRST_DAY}")
    return Selection(days)


def day_counts(page: bytes) -> tuple[str, dict[date, int]]:
    """The header of a copy's table (its layout) and the count the table gives each day.

    A cell in the column of year Y on the row dated D counts the day D - 364 * (D.year - Y): the
    same weekday in year Y. From 2021 to 2023 the page is a rolling year: rows dated in the
    previous year leave the current-year cell blank, and their year-Y cell is still the day of
    year Y with D's weekday (row 6/29/2020 of the 2021-01-15 table: 625,235 is 2020-06-29 and
    2,455,536 is 2019-07-01, today's /2019 value). A cell whose day falls outside year Y is
    dropped: that happens only on rows dated Dec 29-31, and there TSA's alignment is not stable
    (row 12/31/2021's "2020" cell is 2021-01-01's count in the 2022 table but 2020-01-03's in the
    2021 table); every such day is printed in another cell or on a year page. A blank cell is no
    count; any other cell that is not a count, an unknown header, or two counts for one day make
    the copy unreadable.
    """
    try:
        text = page.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UnreadableCopy("not UTF-8") from error
    tables = [rows for rows in map(_rows, _TABLE.findall(text)) if rows and rows[0][:1] == ["Date"]]
    if len(tables) != 1:
        raise UnreadableCopy(f"{len(tables)} tables headed Date")
    header, *body = tables[0]
    years = [_column_year(name) for name in header[1:]]
    counts: dict[date, int] = {}
    for row in body:
        if len(row) != len(header):
            raise UnreadableCopy(f"row {row[:1]} has {len(row)} cells, the header {len(header)}")
        shown = _us_date(row[0])
        for column_year, cell in zip(years, row[1:], strict=True):
            if cell == "":
                continue
            if not _COUNT.fullmatch(cell):
                raise UnreadableCopy(f"cell {cell!r} on row {row[0]}")
            year = column_year(shown)
            if year > shown.year:
                raise UnreadableCopy(f"a {year} count on row {row[0]}")
            day = shown - timedelta(days=WEEK_YEAR * (shown.year - year))
            if day.year != year:
                continue
            count = int(cell.replace(",", ""))
            if counts.setdefault(day, count) != count:
                raise UnreadableCopy(f"two counts for {day}: {counts[day]} and {count}")
    return " | ".join(header), counts


def _column_year(name: str) -> Callable[[date], int]:
    """The year a column's counts are in, given the day of their row."""
    if name in _YEARS_BACK:
        back = _YEARS_BACK[name]
        return lambda shown: shown.year - back
    match = _YEAR_HEADER.fullmatch(name)
    if match is None:
        raise UnreadableCopy(f"column {name!r}")
    year = int(match[1])
    return lambda shown: year


def _rows(table: str) -> list[list[str]]:
    """The table's rows as cell texts. A row with no cells at all is markup, not data (the
    2020-09-01 table has an empty <tr></tr> after 4/30/2020)."""
    rows = ([" ".join(html.unescape(_TAG.sub(" ", cell)).split()) for cell in _CELL.findall(row)]
            for row in _ROW.findall(table))
    return [row for row in rows if row]


def _us_date(value: str) -> date:
    match = _US_DATE.fullmatch(value)
    if match is None:
        raise UnreadableCopy(f"row date {value!r}")
    month, day, year = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError as error:
        raise UnreadableCopy(f"row date {value!r}") from error


class TsaThroughputAdapter:
    """A day's first Record is the first copy that shows it; each changed value is a new one."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        days = parse_selection(self.selection)
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root,
                               discovery_cursor=max(last for _, last in self.selection["captures"]))
        # The Archive's listings are the evidence of which captures existed and were picked:
        # listed in the Adapter-run Manifest with the copies.
        for listing in self.selection["listings"]:
            try:
                recorder.load(listing)
            except FileNotFoundError:
                recorder.gap(listing, "capture_missing")
        # day -> (capture time, count, copy) from every copy that shows it
        shown: dict[date, list[tuple[datetime, int, dict[str, Any]]]] = defaultdict(list)
        layouts: Counter[str] = Counter()
        for name in self.selection["copies"]:
            try:
                capture = recorder.load(name)
                layout, counts = day_counts(read_copy(recorder.load, name))
            except FileNotFoundError:
                recorder.gap(name, "capture_missing")
                continue
            except UnreadableCopy as error:
                recorder.gap(name, f"unknown_layout:{error}")
                continue
            layouts[layout] += 1
            opened = copy_time(capture.url)
            for day, count in counts.items():
                if day in days:
                    shown[day].append((opened, count, capture.as_provenance()))
        # A capture the listing names that the Archive would not serve whole (acquire.py).
        for url in self.selection["unserved"]:
            recorder.gap(url, "copy_not_served")
        for day in days.each_day():
            prints = sorted(shown.get(day, ()), key=lambda seen: (seen[0], seen[2]["url"]))
            if not prints:
                recorder.gap(None, f"never_captured:{day}", time_range=(day.isoformat(), day.isoformat()))
                continue
            last: int | None = None
            for opened, count, provenance in prints:
                if count != last:
                    recorder.record(_record(day, count, opened, provenance, first=last is None))
                    last = count
        return recorder.finish(extras={"layouts": dict(sorted(layouts.items()))})


def _record(day: date, count: int, opened: datetime, provenance: dict[str, Any], *, first: bool) -> Record:
    since = f"{opened:%Y-%m-%dT%H:%M:%SZ}"
    return Record(
        record_id=f"{SOURCE_ID}:{day}:{since}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=day.isoformat(), vintage_key=since, native_order=since, available_at=opened,
        availability=AvailabilityEvidence("exact", "exact_payload_capture", provenance["url"]),
        payload_kind="row",
        payload={"date": day.isoformat(), "travelers": count, "first_captured": first, "since": since},
        provenance=provenance, license_tag=LICENSE_TAG)
