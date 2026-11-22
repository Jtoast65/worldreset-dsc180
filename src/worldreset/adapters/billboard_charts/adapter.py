"""Billboard Hot 100 and Billboard 200 charts, read from the utdata re-host (see README.md).

One Record per chart x chart_week x rank. From 2022 the re-host commits each scraped chart as
``data-scraped/<chart>/<year>/<chart_week>.csv``; every commit that changed a file is one
snapshot of that chart week. Earlier weeks exist only in the combined
``data-out/<chart>-current.csv``: one copy, read for that week's rows. A selection names the chart weeks and, for each, its commits:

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
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Snapshot, changes
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "billboard-charts"
ARCHETYPE = "event_tables"
ADAPTER_VERSION = "billboard-charts-v1"      # raise it whenever a parsing or time rule changes
ZONE = "America/New_York"
LICENSE_TAG = "utdata-rwd-billboard:billboard-chart-facts:internal-research-only"
CHARTS = ("hot-100", "billboard-200")
SAFETY_CHECK_FROM = date(2022, 7, 26)        # re-host scrapes every Tue-Fri from here on
# Re-host commits whose file is a scraper glitch, not a Billboard chart: skipped, so the week's
# first usable copy is the commit that fixed it (a later opening is acceptable, an earlier one a leak).
SKIP_COMMITS = {
    "e404fda",   # 2025-08-02 "fixing scrape after billboard redesign": reformatted two files
    "54a4e9d",   # 2023-07-05 first copy of 2023-07-08: blank performer, shifted columns (fixed in 2bb1be8)
    "0f52a0e",   # 2026-09-22 first copy of 2026-09-19: "WEEKS ON CHART" text in wks_on_chart (fixed in 9061d45)
    "e538bc1",   # 2026-09-23 first copy of 2026-09-26: same glitch (fixed in 9061d45)
}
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

def _int_or_none(text: str | None) -> int | None:
    text = (text or "").strip()
    return None if text in NEW_ENTRY else int(text)


def parse_chart(body: bytes) -> dict[str, dict[str, dict[str, Any]]]:
    """chart_week -> rank -> row values. A per-week file holds one week; the combined
    ``data-out`` file holds all of them. Only the columns we keep are read, so a column the
    re-host adds later is not a change."""
    weeks: dict[str, dict[str, dict[str, Any]]] = {}
    for row in csv.DictReader(io.StringIO(body.decode("utf-8-sig"))):
        rank = int(row["current_week"])
        weeks.setdefault(row["chart_week"].strip(), {})[str(rank)] = {
            "title": row["title"].strip(),
            "performer": row["performer"].strip(),
            "last_week": _int_or_none(row.get("last_week")),     # a new entry: empty
            "peak_pos": int(row["peak_pos"]),
            "wks_on_chart": int(row["wks_on_chart"]),
        }
    if not weeks:
        raise ValueError("empty chart file")
    return weeks


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


class BillboardChartsAdapter:
    """One Record per chart row version across the selected chart weeks."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self._parsed: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}

    def _rows(self, recorder: RunRecorder, filename: str, chart_week: str) -> dict[str, dict[str, Any]]:
        """One week's rows from a capture; the combined data-out file is parsed only once."""
        capture = recorder.load(filename)
        if filename not in self._parsed:
            self._parsed[filename] = parse_chart(capture.path.read_bytes())
        if chart_week not in self._parsed[filename]:
            raise ValueError(f"{chart_week} not in {filename}")
        return self._parsed[filename][chart_week]

    def _snapshots(self, recorder: RunRecorder, week: dict[str, Any]) -> list[Snapshot]:
        """The readable commits of one chart week, oldest first; an unreadable one is a Gap."""
        chart, chart_week = week["chart"], date.fromisoformat(week["chart_week"])
        posted = end_of_day(posting_day(chart_week), ZONE)
        snapshots: list[Snapshot] = []
        commits = sorted(week.get("commits", []), key=lambda c: _utc(c["committed_at"]))
        for item in commits:
            if item["commit"] in SKIP_COMMITS:
                continue
            try:
                rows = self._rows(recorder, item["filename"], week["chart_week"])
                capture = recorder.load(item["filename"])
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(item["filename"], f"capture_unavailable:{type(error).__name__}")
                continue
            committed = _utc(item["committed_at"])
            if not snapshots:
                # First copy: the end of the posting day, or the commit time if it came later.
                opens = posted
                evidence = AvailabilityEvidence(
                    "day", "source_declared_time",
                    f"posting_calendar#chart={chart};chart_week={chart_week}", ZONE)
                if posting_day(chart_week) >= SAFETY_CHECK_FROM and committed > posted:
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
        for week in self.selection.get("weeks", []):
            chart, chart_week = week["chart"], week["chart_week"]
            if chart not in CHARTS:
                raise ValueError(f"unknown chart {chart!r}")
            if (chart, chart_week) in KNOWN_GAPS:
                recorder.gap(f"{chart}/{chart_week}", "not_in_rehost")
                continue
            for change in changes(self._snapshots(recorder, week)):
                if change.deleted:
                    continue        # a chart never loses a rank; a short file is caught above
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