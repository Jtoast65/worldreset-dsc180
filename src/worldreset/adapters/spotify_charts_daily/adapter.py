"""Spotify daily charts: one Record per date, region, chart and rank (see README.md)."""

from __future__ import annotations

import csv
import gzip
import html
import io
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "spotify-charts-daily"
ARCHETYPE = "event_tables"
ADAPTER_VERSION = "spotify-charts-daily-v1"
KAGGLE_TAG = "kaggle:spotify-charts-odbl:attribute-share-alike"
KWORB_TAG = "kworb:spotify-mirror:no-license-stated"
_REGION = {"global": "global", "united states": "us", "us": "us"}
_TITLE = re.compile(r"Spotify Daily Chart - (.+?) - (\d{4}/\d{2}/\d{2})")
_CELL = re.compile(r"<td\b[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)
_ARTIST = re.compile(r'href="\.\./artist/[^"]+"[^>]*>([^<]+)')
_TRACK = re.compile(r'href="\.\./track/([A-Za-z0-9]+)\.html"[^>]*>([^<]+)')
_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)


def _open(body: bytes) -> str:
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body.decode("utf-8-sig")


def _instant(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _region(name: str) -> str:
    key = " ".join(name.strip().lower().split())
    return _REGION.get(key, key)


def _track_id(url: str) -> str:
    return url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]


def _whole(text: str) -> int | None:
    cleaned = text.strip().replace(",", "")
    if not cleaned or not cleaned.isdigit():
        return None
    return int(cleaned)


def parse_kaggle(body: bytes) -> list[dict[str, Any]]:
    """Rows of one Kaggle charts CSV. ``streams`` is null when the cell is empty (viral50)."""
    reader = csv.DictReader(io.StringIO(_open(body)))
    rows = []
    for item in reader:
        fields = {str(key).strip().lower(): (value or "").strip()
                  for key, value in item.items() if key}
        shown = fields.get("date") or ""
        rank = _whole(fields.get("rank") or "")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", shown) or rank is None:
            continue
        rows.append({
            "date": shown, "region": _region(fields.get("region") or ""),
            "chart": (fields.get("chart") or "").strip().lower(), "rank": rank,
            "track": fields.get("title") or "", "artist": fields.get("artist") or "",
            "streams": _whole(fields.get("streams") or ""),
            "track_id": _track_id(fields.get("url") or ""),
        })
    return rows


def parse_kworb(body: bytes, *, filename: str) -> tuple[str, str, str, list[dict[str, Any]]]:
    """One kworb daily page: chart date, region, chart, and its rows."""
    text = _open(body)
    title = _TITLE.search(text)
    if title is None:
        raise ValueError("kworb page has no Spotify Daily Chart title")
    shown = title.group(2).replace("/", "-")
    chart = "viral50" if "viral" in filename else "top200"
    rows = []
    for raw in _ROW.findall(text):
        cells = _CELL.findall(raw)
        if len(cells) < 7:
            continue
        rank = _whole(re.sub(r"<[^>]+>", "", cells[0]))
        track = _TRACK.search(cells[2])
        if rank is None or track is None:
            continue
        artist = _ARTIST.search(cells[2])
        rows.append({
            "date": shown, "region": _region(title.group(1)), "chart": chart, "rank": rank,
            "track": html.unescape(track.group(2)).strip(),
            "artist": html.unescape(artist.group(1)).strip() if artist else "",
            "streams": _whole(re.sub(r"<[^>]+>", "", cells[6])),
            "track_id": track.group(1),
        })
    if not rows:
        raise ValueError("kworb page has no chart rows")
    return shown, _region(title.group(1)), chart, rows


def _days(start: str, end: str) -> list[date]:
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    found = []
    day = first
    while day <= last:
        found.append(day)
        day += timedelta(days=1)
    return found


class SpotifyChartsDailyAdapter:
    """Kaggle rows open at the end of the next UTC day. A kworb row opens at its first capture."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        held = self._rows(recorder)
        self._missing(recorder, held)
        for key in sorted(held):
            item = held[key]
            recorder.record(Record(
                record_id=f"{SOURCE_ID}:{key}:1", source_id=SOURCE_ID, archetype=ARCHETYPE,
                logical_key=key, vintage_key="1", native_order=item["row"]["date"],
                available_at=item["opened"], availability=item["availability"],
                payload_kind="row", payload=item["row"], provenance=item["provenance"],
                license_tag=item["license_tag"]))
        return recorder.finish()

    def _rows(self, recorder: RunRecorder) -> dict[str, dict[str, Any]]:
        held: dict[str, dict[str, Any]] = {}
        for item in self.selection.get("captures") or []:
            filename = item.get("filename")
            if not isinstance(filename, str):
                recorder.gap(None, "snapshot_invalid:capture has no filename")
                continue
            try:
                capture = recorder.load(filename)
                body = capture.path.read_bytes()
                if item.get("route") == "kworb":
                    self._kworb(held, item, capture.url, body)
                else:
                    self._kaggle(held, capture.url, body)
            except (OSError, ValueError, KeyError, TypeError, csv.Error, UnicodeError):
                recorder.gap(filename, "snapshot_invalid")
        return held

    def _kaggle(self, held: dict[str, dict[str, Any]], url: str, body: bytes) -> None:
        for row in parse_kaggle(body):
            shown = date.fromisoformat(row["date"])
            opened = end_of_day(shown + timedelta(days=1), "UTC")
            evidence = AvailabilityEvidence(
                "day", "source_declared_time",
                f"{url}#chart_date={row['date']};open=end_of_next_utc_day",
                source_local_zone="UTC")
            self._keep(held, row, opened, evidence, {"url": url}, KAGGLE_TAG)

    def _kworb(self, held: dict[str, dict[str, Any]], item: dict[str, Any], url: str,
               body: bytes) -> None:
        _shown, _region_name, _chart, rows = parse_kworb(body, filename=item["filename"])
        opened = _instant(item["captured_at"])
        evidence = AvailabilityEvidence(
            "exact", "exact_payload_capture", f"{url}#captured_at={item['captured_at']}")
        for row in rows:
            self._keep(held, row, opened, evidence, {"url": url}, KWORB_TAG)

    def _keep(self, held: dict[str, dict[str, Any]], row: dict[str, Any], opened: datetime,
              evidence: AvailabilityEvidence, provenance: dict[str, str], license_tag: str) -> None:
        if not self._selected(row):
            return
        key = f"{row['date']}|{row['region']}|{row['chart']}|{row['rank']}"
        current = held.get(key)
        if current is not None and current["opened"] <= opened:
            return
        held[key] = {"row": row, "opened": opened, "availability": evidence,
                     "provenance": provenance, "license_tag": license_tag}

    def _selected(self, row: dict[str, Any]) -> bool:
        start, end = self.selection.get("start_day"), self.selection.get("end_day")
        if isinstance(start, str) and isinstance(end, str) and not start <= row["date"] <= end:
            return False
        regions, charts = self.selection.get("regions"), self.selection.get("charts")
        if isinstance(regions, list) and row["region"] not in regions:
            return False
        return not isinstance(charts, list) or row["chart"] in charts

    def _missing(self, recorder: RunRecorder, held: dict[str, dict[str, Any]]) -> None:
        start, end = self.selection.get("start_day"), self.selection.get("end_day")
        regions, charts = self.selection.get("regions"), self.selection.get("charts")
        if not all(isinstance(value, str) for value in (start, end)):
            return
        if not isinstance(regions, list) or not isinstance(charts, list):
            return
        present = {key.rsplit("|", 1)[0] for key in held}
        for day in _days(start, end):
            for region in regions:
                for chart in charts:
                    label = f"{day.isoformat()}|{region}|{chart}"
                    if label not in present:
                        recorder.gap(None, f"chart_not_captured:{label}")
