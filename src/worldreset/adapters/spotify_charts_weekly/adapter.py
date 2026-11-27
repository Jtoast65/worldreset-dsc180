"""Spotify weekly charts: one Record per chart week, chart and rank (see README.md).

Each Wayback copy of Spotify's public charts endpoint shows the latest global weekly charts, songs,
albums and artists with 50 ranks each, dated by the Thursday that ends the chart week. A chart
week and chart opens at the first copy that shows it; a later copy of the same week and chart
adds nothing. Every Thursday the selection names, for each chart, with no copy is a Gap.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

SOURCE_ID = "spotify-charts-weekly"
ARCHETYPE = "event_tables"
# v2: weeks from start_week..end_week with a Gap per uncaptured chart; first copy per week and
# chart; uri; copies dated by the capture the Archive served.
ADAPTER_VERSION = "spotify-charts-weekly-v2"
LICENSE_TAG = "spotify:public-charts:wayback-only"
ENDPOINT = "https://charts-spotify-com-service.spotify.com/public/v0/charts"
# The payload's chart alias -> our chart name, the entry's metadata key, and that metadata's name
# and URI keys. Any other alias is another chart, not this Source's.
CHARTS = {
    "REGIONAL_GLOBAL_WEEKLY": ("songs", "trackMetadata", "trackName", "trackUri"),
    "ALBUM_GLOBAL_WEEKLY": ("albums", "albumMetadata", "albumName", "albumUri"),
    "ARTIST_GLOBAL_WEEKLY": ("artists", "artistMetadata", "artistName", "artistUri"),
}
RANKS = 50
THURSDAY = 3


@dataclass(frozen=True)
class Weeks:
    """The chart weeks a selection asks for, by their Thursdays ``first``..``last``."""

    first: date
    last: date

    def thursdays(self) -> Iterator[date]:
        week = self.first
        while week <= self.last:
            yield week
            week += timedelta(days=7)


def parse_weeks(selection: Mapping[str, Any]) -> Weeks:
    """The selection's ``start_week`` and ``end_week``, both Thursdays, checked once."""
    weeks = Weeks(date.fromisoformat(selection["start_week"]), date.fromisoformat(selection["end_week"]))
    if weeks.first.weekday() != THURSDAY or weeks.last.weekday() != THURSDAY or weeks.first > weeks.last:
        raise ValueError(f"start_week {weeks.first} and end_week {weeks.last} must be Thursdays, in order")
    return weeks


class UnreadableCopy(ValueError):
    """A Wayback copy that is not the charts payload this Adapter reads: a Gap, not Records."""


def parse_weekly(body: bytes) -> list[dict[str, Any]]:
    """The rows of one copy of the endpoint's payload, for the three charts of ``CHARTS``."""
    try:
        data = json.loads(body)
    except ValueError as error:               # not JSON, or not UTF-8
        raise UnreadableCopy(f"not JSON: {error}") from error
    rows = []
    for block in _at(data, "chartEntryViewResponses"):
        chart = CHARTS.get(_at(block, "displayChart", "chartMetadata", "alias"))
        if chart is None:
            continue
        name, metadata, name_key, uri_key = chart
        week = _week(_at(block, "displayChart", "date"))
        for entry in _at(block, "entries"):
            meta = _at(entry, metadata)
            rank = _at(entry, "chartEntryData", "currentRank")
            if not isinstance(rank, int) or rank < 1:
                raise UnreadableCopy(f"{name} rank {rank!r}")
            # Songs and albums credit artists; an artist entry is the artist and has none.
            rows.append({"week": week, "chart": name, "rank": rank, "name": _at(meta, name_key),
                         "artist": ", ".join(_at(artist, "name") for artist in meta.get("artists", [])),
                         "uri": _at(meta, uri_key)})
    charted = [(row["chart"], row["rank"]) for row in rows]
    if not rows or len(set(charted)) != len(charted):
        raise UnreadableCopy(f"{len(rows)} rows, {len(charted) - len(set(charted))} repeated ranks")
    return rows


def _at(value: Any, *path: str) -> Any:
    """``value[path[0]][path[1]]...`` of a payload; a step that is missing is an unreadable copy."""
    for key in path:
        if not isinstance(value, dict) or key not in value:
            raise UnreadableCopy(f"no {'.'.join(path)}")
        value = value[key]
    return value


def _week(value: Any) -> str:
    try:
        week = date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise UnreadableCopy(f"chart date {value!r}") from error
    if week.weekday() != THURSDAY:
        raise UnreadableCopy(f"chart date {week} is not a Thursday")
    return week.isoformat()


class SpotifyChartsWeeklyAdapter:
    """The first copy that shows a chart week and chart is its Records; a later copy adds nothing."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        weeks = parse_weeks(self.selection)
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=weeks.last.isoformat())
        # The Archive's listing is the evidence of which captures existed and were picked: listed
        # in the Adapter-run Manifest with the copies.
        try:
            recorder.load(self.selection["listing"])
        except FileNotFoundError:
            recorder.gap(self.selection["listing"], "capture_missing")
        copies: list[tuple[datetime, str, list[dict[str, Any]]]] = []
        for name in self.selection["copies"]:
            try:
                served = recorder.load(name).url
                rows = parse_weekly(read_copy(recorder.load, name))
            except FileNotFoundError:
                recorder.gap(name, "capture_missing")
                continue
            except UnreadableCopy as error:
                recorder.gap(name, f"copy_unreadable:{error}")
                continue
            copies.append((copy_time(served), served, rows))
        # A capture the listing names that the Archive would not serve whole (acquire.py).
        for url in self.selection["unserved"]:
            recorder.gap(url, "copy_not_served")
        # (week, chart) -> its ranks, from the first copy that shows that week's chart.
        seen: dict[tuple[str, str], set[int]] = {}
        for opened, served, rows in sorted(copies, key=lambda copy: copy[0]):
            wanted = [row for row in rows if weeks.first.isoformat() <= row["week"] <= weeks.last.isoformat()
                      and (row["week"], row["chart"]) not in seen]
            evidence = AvailabilityEvidence("exact", "exact_payload_capture", served)
            for row in wanted:
                seen.setdefault((row["week"], row["chart"]), set()).add(row["rank"])
                key = f"{row['week']}|{row['chart']}|{row['rank']}"
                recorder.record(Record(
                    record_id=f"{SOURCE_ID}:{key}:1", source_id=SOURCE_ID, archetype=ARCHETYPE,
                    logical_key=key, vintage_key="1", native_order=row["week"], available_at=opened,
                    availability=evidence, payload_kind="row", payload=row,
                    provenance={"url": served}, license_tag=LICENSE_TAG))
        for week in map(str, weeks.thursdays()):
            for chart in (name for name, *_ in CHARTS.values()):
                ranks = seen.get((week, chart))
                if ranks is None:
                    recorder.gap(None, f"chart_not_captured:{week}|{chart}", time_range=(week, week))
                    continue
                for rank in sorted(set(range(1, RANKS + 1)) - ranks):
                    recorder.gap(None, f"rank_missing:{week}|{chart}|{rank}", time_range=(week, week))
        return recorder.finish()
