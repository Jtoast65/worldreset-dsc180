"""Billboard Hot 100 and Billboard 200 charts, read from the utdata re-host (see README.md).

One Record per chart x chart_week x rank. Weekly scrapes and the two historical
archives are replayed at their upstream commits. A selection names the chart weeks
and, for each, its commits:

    {"weeks": [{"chart": "billboard-200", "chart_week": "2023-12-09",
                "commits": [{"commit": "19017c2", "committed_at": "2023-12-05T15:19:08Z",
                             "filename": "billboard-200/2023-12-09@19017c2.csv"}, ...]}]}

When a row becomes visible:
- the first snapshot opens at the end of the posting day, New York time;
- from 2022-07-26 on, if that first commit came later, it opens at the commit time instead;
- a later commit that changed a row (a Billboard fix) opens at its commit time.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Snapshot, changes
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "billboard-charts"
ARCHETYPE = "event_tables"
ADAPTER_VERSION = "billboard-charts-v2"
ZONE = "America/New_York"
LICENSE_TAG = "utdata-rwd-billboard:billboard-chart-facts:internal-research-only"
CHARTS = {"hot-100": 100, "billboard-200": 200}
SAFETY_CHECK_FROM = date(2022, 7, 26)        # re-host scrapes every Tue-Fri from here on
# Chart weeks missing from the re-host: declared as Gaps.
KNOWN_GAPS = {("hot-100", "2018-01-03")}
# How the re-host marks a new entry's last_week: "-" in data-scraped, NA or 0 in data-out.
NEW_ENTRY = {"", "-", "NA", "0"}


# ---------- when a chart was posted ----------

def load_calendar() -> dict[date, date]:
    """chart_week -> posting day for the weeks that break the normal rule."""
    text = (Path(__file__).parent / "posting_calendar.csv").read_text(encoding="utf-8")
    return {date.fromisoformat(row["chart_week"]): date.fromisoformat(row["posting_day"])
            for row in csv.DictReader(io.StringIO(text))}


CALENDAR = load_calendar()


def _nth_monday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta((0 - first.weekday()) % 7 + 7 * (n - 1))


def _observed_monday(day: date) -> date | None:
    """The Monday a fixed-date holiday is observed on, if any (Monday itself, or Sunday -> Monday)."""
    if day.weekday() == 0:
        return day
    if day.weekday() == 6:
        return day + timedelta(1)
    return None


def monday_holidays(year: int) -> set[date]:
    """Monday holidays that push Billboard's posting to Wednesday."""
    last_may = date(year, 5, 31) - timedelta(date(year, 5, 31).weekday())
    days = {_nth_monday(year, 1, 3),            # MLK
            _nth_monday(year, 2, 3),            # Presidents' Day
            last_may,                           # Memorial Day
            _nth_monday(year, 9, 1)}            # Labor Day
    for month, mday in ((1, 1), (7, 4), (12, 25)):   # New Year, July 4, Christmas
        observed = _observed_monday(date(year, month, mday))
        if observed:
            days.add(observed)
    if year == 2023:
        days.add(date(2023, 6, 19))             # Juneteenth counts only in 2023
    return days


def posting_day(chart_week: date) -> date:
    """The day Billboard posted the chart dated ``chart_week``."""
    if chart_week in CALENDAR:
        return CALENDAR[chart_week]
    tuesday = chart_week - timedelta(11 if chart_week.year == 2017 else 4)
    monday = tuesday - timedelta(1)
    if monday in monday_holidays(monday.year):
        return tuesday + timedelta(1)           # holiday week: Wednesday
    return tuesday


# ---------- reading one chart file ----------

def _int_or_none(text: str) -> int | None:
    text = text.strip()
    return None if text in NEW_ENTRY else int(text)


def parse_week(source_rows: list[dict[str, str]], chart: str) -> dict[str, dict[str, Any]]:
    """Accept a complete ranking before comparing it with an earlier snapshot."""
    rows = {}
    size = CHARTS[chart]
    for row in source_rows:
        if any(row[field] is None for field in
               ("current_week", "title", "performer", "last_week", "peak_pos", "wks_on_chart")):
            raise ValueError("incomplete CSV row")
        rank = int(row["current_week"])
        if not 1 <= rank <= size or str(rank) in rows:
            raise ValueError(f"invalid or duplicate rank {rank}")
        title, performer = row["title"].strip(), row["performer"].strip()
        if not title or not performer:
            raise ValueError(f"missing title or performer at rank {rank}")
        rows[str(rank)] = {
            "title": title,
            "performer": performer,
            "last_week": _int_or_none(row["last_week"]),     # a new entry: empty
            "peak_pos": int(row["peak_pos"]),
            "wks_on_chart": int(row["wks_on_chart"]),
        }
    if len(rows) != size:
        raise ValueError(f"expected ranks 1..{size}, received {len(rows)}")
    return rows


ChartFile = tuple[CapturedArtifact, dict[str, list[dict[str, str]]]]


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


class BillboardChartsAdapter:
    """One Record per chart row version across the selected chart weeks."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def _snapshots(self, recorder: RunRecorder, week: dict[str, Any],
                   read: Callable[[str], ChartFile]) -> list[Snapshot]:
        """The readable commits of one chart week, oldest first; an unreadable one is a Gap."""
        chart, chart_week = week["chart"], date.fromisoformat(week["chart_week"])
        posted = end_of_day(posting_day(chart_week), ZONE)
        snapshots: list[Snapshot] = []
        commits = sorted(week.get("commits", []), key=lambda c: _utc(c["committed_at"]))
        for index, item in enumerate(commits):
            try:
                capture, chart_weeks = read(item["filename"])
            except (OSError, ValueError, KeyError, csv.Error) as error:
                recorder.gap(item["filename"], f"capture_unavailable:{type(error).__name__}",
                             time_range=(week["chart_week"], week["chart_week"]))
                continue
            try:
                rows = parse_week(chart_weeks.get(week["chart_week"], []), chart)
            except (ValueError, KeyError) as error:
                recorder.gap(item["filename"], f"invalid_chart:{error}",
                             time_range=(week["chart_week"], week["chart_week"]))
                continue
            committed = _utc(item["committed_at"])
            if not snapshots:
                # First copy: the end of the posting day, or the commit time if it came later.
                opens = posted
                evidence = AvailabilityEvidence(
                    "day", "source_declared_time",
                    f"posting_calendar#chart={chart};chart_week={chart_week}", ZONE)
                if (index or posting_day(chart_week) >= SAFETY_CHECK_FROM) and committed > posted:
                    opens = committed           # the chart was not in the re-host by its posting day
                    evidence = AvailabilityEvidence(
                        "exact", "exact_payload_capture", f"{capture.locator}#commit={item['commit']}")
            else:
                # A later commit: a fix opens when it was committed, never before the first copy.
                opens = max(committed, snapshots[-1].available_at)
                evidence = AvailabilityEvidence(
                    "exact", "exact_payload_capture", f"{capture.locator}#commit={item['commit']}")
            snapshots.append(Snapshot(
                vintage_key=item["commit"], order=committed.isoformat(), available_at=opens,
                availability=evidence, provenance=capture.as_provenance(), rows=rows))
        return snapshots

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        weeks = self.selection.get("weeks", [])
        wanted: dict[str, set[str]] = defaultdict(set)
        for week in weeks:
            for item in week.get("commits", []):
                wanted[item["filename"]].add(week["chart_week"])

        @cache
        def read(filename: str) -> ChartFile:
            # An archive covers decades. Verify and scan it once, keeping only selected weeks.
            capture = recorder.load(filename)
            grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
            with capture.path.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    if row["chart_week"] in wanted[filename]:
                        grouped[row["chart_week"]].append(row)
            return capture, grouped

        for week in weeks:
            chart, chart_week = week["chart"], week["chart_week"]
            if chart not in CHARTS:
                raise ValueError(f"unknown chart {chart!r}")
            if (chart, chart_week) in KNOWN_GAPS or not week.get("commits"):
                recorder.gap(f"{chart}/{chart_week}", "not_in_rehost")
                continue
            for change in changes(self._snapshots(recorder, week, read)):
                snap, rank = change.snapshot, int(change.key)
                key = f"{chart}:{chart_week}:{rank}"
                recorder.record(Record(
                    record_id=f"{SOURCE_ID}:{key}:{snap.vintage_key}", source_id=SOURCE_ID,
                    archetype=ARCHETYPE, logical_key=key, vintage_key=snap.vintage_key,
                    native_order=snap.order, available_at=snap.available_at,
                    availability=snap.availability, payload_kind="chart_entry",
                    payload={"chart": chart, "chart_week": chart_week, "rank": rank,
                             **change.row},
                    provenance=dict(snap.provenance), license_tag=LICENSE_TAG))
        return recorder.finish()
