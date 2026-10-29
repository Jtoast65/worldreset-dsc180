"""Netflix weekly Top 10: one Record per week, list, rank and country (see README.md)."""

from __future__ import annotations

import csv
import gzip
import io
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Snapshot, changes
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "netflix-top10"
ARCHETYPE = "event_tables"
ADAPTER_VERSION = "netflix-top10-v1"
LICENSE_TAG = "netflix:tudum-top10:counsel-before-public-release"
ZONE = "America/Los_Angeles"
LAUNCH = date(2021, 11, 16)
VIEWS_START = date(2023, 6, 18)
GLOBAL = "Global"


def week_gate(week: date) -> datetime:
    """The end of the Tuesday after ``week``, or the end of the launch day when that is later."""
    tuesday = week + timedelta(days=2)
    return max(end_of_day(tuesday, ZONE), end_of_day(LAUNCH, ZONE))


def _open(body: bytes) -> str:
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body.decode("utf-8-sig")


def _int(value: str) -> int | None:
    text = value.strip().replace(",", "")
    if not text:
        return None
    return int(text)


def parse_tsv(body: bytes, *, country: str | None, weeks: set[str] | None,
              country_filter: set[str] | None) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Rows keyed by week, category, rank and country, plus the header names."""
    reader = csv.DictReader(io.StringIO(_open(body)), delimiter="\t")
    header = list(reader.fieldnames or [])
    rows: dict[str, dict[str, Any]] = {}
    for item in reader:
        week = (item.get("week") or "").strip()
        if not week or (weeks is not None and week not in weeks):
            continue
        iso = (item.get("country_iso2") or "").strip()
        where = country or iso or GLOBAL
        if country_filter is not None and where not in country_filter and where != GLOBAL:
            continue
        rank = _int(item.get("weekly_rank") or "")
        if rank is None:
            continue
        shown = date.fromisoformat(week)
        views = _int(item.get("weekly_views") or "")
        if shown < VIEWS_START:
            views = None
        row = {
            "week": week,
            "category": (item.get("category") or "").strip(),
            "weekly_rank": rank,
            "country": where,
            "show_title": (item.get("show_title") or "").strip(),
            "season_title": (item.get("season_title") or "").strip(),
            "hours_viewed": _int(item.get("weekly_hours_viewed") or ""),
            "views": views,
            "cumulative_weeks": _int(item.get("cumulative_weeks_in_top_10") or ""),
        }
        rows[_key(row)] = row
    return rows, header


def _key(row: dict[str, Any]) -> str:
    return f"{row['week']}|{row['category']}|{row['weekly_rank']}|{row['country']}"


def _instant(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _late(week: date, captured: datetime) -> bool:
    """True when ``captured`` falls more than a day after the Tuesday in Pacific time."""
    tuesday = week + timedelta(days=2)
    captured_day = captured.astimezone(ZoneInfo(ZONE)).date()
    return (captured_day - tuesday).days > 1


class NetflixTop10Adapter:
    """Whole TSV snapshots. A changed row is a new version; a row that leaves the file is a Gap."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        weeks = set(self.selection["weeks"]) if self.selection.get("weeks") else None
        countries = set(self.selection["countries"]) if self.selection.get("countries") else None
        pages = self._pages(recorder)
        deleted: list[str] = []
        layouts: list[str] = []
        seen: set[str] = set()
        for series in ("global", "countries"):
            snapshots = self._snapshots(recorder, series, weeks, countries, layouts)
            for change in changes(snapshots):
                if change.deleted:
                    deleted.append(change.key)
                    recorder.gap(change.snapshot.provenance["raw_locator"],
                                 f"row_left_file:{change.key}")
                    continue
                row = dict(change.row or {})
                self._record(recorder, change.key, row, change.snapshot, pages,
                             first=change.key not in seen)
                seen.add(change.key)
        extras: dict[str, Any] = {}
        if deleted:
            extras["deleted_rows"] = deleted
        if layouts:
            extras["layout_columns"] = sorted(set(layouts))
        return recorder.finish(extras=extras or None)

    def _snapshots(self, recorder: RunRecorder, series: str, weeks: set[str] | None,
                   countries: set[str] | None, layouts: list[str]) -> list[Snapshot]:
        found = []
        for item in self.selection.get("snapshots") or []:
            if item.get("series", "global") != series:
                continue
            filename = item["filename"]
            try:
                capture = recorder.load(filename)
                fixed = GLOBAL if series == "global" else None
                rows, header = parse_tsv(capture.path.read_bytes(), country=fixed, weeks=weeks,
                                          country_filter=countries if series == "countries" else None)
                layouts.extend(header)
                captured = _instant(item["captured_at"])
                found.append(Snapshot(
                    vintage_key=item["captured_at"], order=item["captured_at"],
                    available_at=captured,
                    availability=AvailabilityEvidence(
                        "exact", "exact_payload_capture", f"{capture.url}#captured_at={item['captured_at']}"),
                    provenance=capture.as_provenance(), rows=rows))
            except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
                recorder.gap(filename, f"snapshot_invalid:{error}")
        return found

    def _pages(self, recorder: RunRecorder) -> dict[str, datetime]:
        """The earliest page capture whose text contains each ISO week."""
        found: dict[str, datetime] = {}
        for item in self.selection.get("pages") or []:
            filename = item["filename"]
            try:
                capture = recorder.load(filename)
                text = _open(capture.path.read_bytes())
                captured = _instant(item["captured_at"])
            except (OSError, ValueError, KeyError, TypeError) as error:
                recorder.gap(filename, f"snapshot_invalid:{error}")
                continue
            for week in set(re.findall(r"\d{4}-\d{2}-\d{2}", text)):
                if week not in found or captured < found[week]:
                    found[week] = captured
        return found

    def _record(self, recorder: RunRecorder, key: str, row: dict[str, Any], snapshot: Snapshot,
                pages: dict[str, datetime], *, first: bool) -> None:
        shown = date.fromisoformat(str(row["week"]))
        gate = week_gate(shown)
        late = _late(shown, snapshot.available_at)
        # The first snapshot that holds the row is its first version. A later change opens at
        # that copy. Late weeks and 2025-26 weeks wait for the first page that shows them.
        if first:
            opened = gate
            page = pages.get(row["week"])
            if page is not None and (late or shown.year >= 2025):
                opened = max(gate, page)
        else:
            opened = snapshot.available_at
        payload = dict(row)
        payload["since"] = snapshot.vintage_key
        payload["revised_not_first_print"] = late
        recorder.record(Record(
            record_id=f"{SOURCE_ID}:{key}:{snapshot.vintage_key}", source_id=SOURCE_ID,
            archetype=ARCHETYPE, logical_key=key, vintage_key=snapshot.vintage_key,
            native_order=snapshot.order, available_at=opened, availability=snapshot.availability,
            payload_kind="row", payload=payload, provenance=dict(snapshot.provenance),
            license_tag=LICENSE_TAG))
