"""Spotify weekly charts: one Record per chart week, chart and rank (see README.md)."""

from __future__ import annotations

import gzip
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

SOURCE_ID = "spotify-charts-weekly"
ARCHETYPE = "event_tables"
ADAPTER_VERSION = "spotify-charts-weekly-v1"
LICENSE_TAG = "spotify:public-charts:wayback-only"
_ALIAS = {
    "REGIONAL_GLOBAL_WEEKLY": "songs",
    "ALBUM_GLOBAL_WEEKLY": "albums",
    "ARTIST_GLOBAL_WEEKLY": "artists",
}
_ENTITY = {"TRACK": "songs", "ALBUM": "albums", "ARTIST": "artists"}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_NAME = (
    ("trackMetadata", "trackName"),
    ("albumMetadata", "albumName"),
    ("artistMetadata", "artistName"),
)


def _open(body: bytes) -> str:
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body.decode("utf-8-sig")


def _instant(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _week(value: object) -> str | None:
    text = str(value)[:10]
    if _DATE.fullmatch(text):
        return text
    return None


def _chart(display: dict[str, Any]) -> str | None:
    meta = display.get("chartMetadata") if isinstance(display.get("chartMetadata"), dict) else {}
    alias = _ALIAS.get(str(meta.get("alias") or ""))
    if alias:
        return alias
    return _ENTITY.get(str(meta.get("entityType") or ""))


def _name(entry: dict[str, Any]) -> tuple[str, str]:
    for key, title_key in _NAME:
        meta = entry.get(key)
        if not isinstance(meta, dict) or not meta.get(title_key):
            continue
        artists = meta.get("artists") if isinstance(meta.get("artists"), list) else []
        names = [str(artist["name"]) for artist in artists
                 if isinstance(artist, dict) and artist.get("name")]
        return str(meta[title_key]), ", ".join(names)
    return "", ""


def parse_weekly(body: bytes) -> list[dict[str, Any]]:
    """Rows of one public weekly-charts payload. Streams are not part of this Source."""
    data = json.loads(_open(body))
    blocks = data.get("chartEntryViewResponses") if isinstance(data, dict) else None
    if not isinstance(blocks, list):
        raise TypeError("weekly payload has no chartEntryViewResponses")
    rows = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        display = block.get("displayChart") if isinstance(block.get("displayChart"), dict) else {}
        week, chart = _week(display.get("date")), _chart(display)
        entries = block.get("entries") if isinstance(block.get("entries"), list) else []
        if week is None or chart is None:
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            placement = entry.get("chartEntryData")
            rank = placement.get("currentRank") if isinstance(placement, dict) else None
            name, artist = _name(entry)
            if not isinstance(rank, int) or isinstance(rank, bool) or rank < 1 or not name:
                continue
            rows.append({"week": week, "chart": chart, "rank": rank, "name": name, "artist": artist})
    if not rows:
        raise ValueError("weekly payload has no chart rows")
    return rows


class SpotifyChartsWeeklyAdapter:
    """The first capture that shows a chart week is that week's Record. A later copy adds nothing."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        seen: set[str] = set()
        for item in sorted(self.selection.get("captures") or [], key=lambda one: one.get("captured_at") or ""):
            filename = item.get("filename")
            if not isinstance(filename, str) or not isinstance(item.get("captured_at"), str):
                recorder.gap(filename if isinstance(filename, str) else None, "snapshot_invalid")
                continue
            try:
                capture = recorder.load(filename)
                rows = parse_weekly(capture.path.read_bytes())
                opened = _instant(item["captured_at"])
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, UnicodeError):
                recorder.gap(filename, "snapshot_invalid")
                continue
            fresh = {row["week"] for row in rows} - seen
            evidence = AvailabilityEvidence(
                "exact", "exact_payload_capture",
                f"{capture.url}#captured_at={item['captured_at']}")
            for row in rows:
                if row["week"] not in fresh:
                    continue
                key = f"{row['week']}|{row['chart']}|{row['rank']}"
                recorder.record(Record(
                    record_id=f"{SOURCE_ID}:{key}:1", source_id=SOURCE_ID, archetype=ARCHETYPE,
                    logical_key=key, vintage_key="1", native_order=row["week"],
                    available_at=opened, availability=evidence, payload_kind="row", payload=row,
                    provenance={"url": capture.url}, license_tag=LICENSE_TAG))
            seen.update(row["week"] for row in rows)
        for week in self.selection.get("weeks") or []:
            if week not in seen:
                recorder.gap(None, f"chart_not_captured:{week}")
        return recorder.finish()
