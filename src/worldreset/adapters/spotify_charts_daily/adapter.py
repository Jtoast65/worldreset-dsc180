"""Spotify daily charts: one Record per chart date, region, chart and rank (see README.md).

Two routes feed the same Records:

- Kaggle's re-host of Spotify's charts (``dhruvildave/spotify-charts``, chart dates 2017-01-01 to
  2021-12-31, Top 200 and Viral 50), read straight from its zip. A row opens at the end of the UTC
  day after its chart date.
- kworb's mirror of the daily Top 200, read from the Wayback Machine's copies of
  ``kworb.net/spotify/country/<region>_daily.html``. A row opens when the copy was captured.

Where Kaggle holds a row, its values are served: a kworb copy taken earlier that prints the same
rank and streams only dates it (kworb's track ids and artists are kworb's own, not the chart's).
A kworb row is served only where Kaggle has none (from 2022, and Kaggle's missing days and ranks).
The selection names the chart days, regions and charts; every chart day it names with no row, and
every rank missing from a chart that has rows, is a Gap.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import zipfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import IO, Any

from worldreset.adapters.capture import load_listed_capture
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "spotify-charts-daily"
ARCHETYPE = "event_tables"
# v2: regions limited to the checked ones; trend; every artist of a kworb row; rank Gaps; copies
# dated by the capture the Archive served.
# v3: where Kaggle holds a row, a kworb copy only dates it; its values are not served.
# v4: a Kaggle row a kworb copy prints otherwise is a revised_after_print Gap.
ADAPTER_VERSION = "spotify-charts-daily-v4"
KAGGLE_TAG = "kaggle:spotify-charts-odbl:attribute-share-alike"
KWORB_TAG = "kworb:spotify-mirror:no-license-stated"
KAGGLE_URL = "https://www.kaggle.com/api/v1/datasets/download/dhruvildave/spotify-charts"
KAGGLE_MANIFEST = "kaggle/_manifest.json"
KAGGLE_MEMBER = "charts.csv"
KAGGLE_HEADER = ["title", "rank", "date", "artist", "url", "region", "chart", "trend", "streams"]
KAGGLE_LAST_DAY = date(2021, 12, 31)
# The regions whose Kaggle rows equal the copies Spotify printed at the time, by code (kworb's file
# name and spotifycharts.com's URL use it) -> the name Kaggle's `region` column and kworb's page
# title print. Kaggle's early-2017 United Kingdom charts differ from the copies taken that day in
# every row through 2017-06-14 (a later recount), so a region joins this table only after the
# same comparison (see the card, "Selection and Raw captures").
REGIONS = {"global": "Global", "us": "United States"}
CHART_RANKS = {"top200": 200, "viral50": 50}
KAGGLE_TRENDS = {"SAME_POSITION", "MOVE_UP", "MOVE_DOWN", "NEW_ENTRY"}
_TRACK_URL = re.compile(r"https://open\.spotify\.com/track/([A-Za-z0-9]{22})")
_KWORB_TITLE = re.compile(r"Spotify Daily Chart - (.+?) - (\d{4})/(\d{2})/(\d{2})")
_THEAD = re.compile(r"<thead>(.*?)</thead>", re.DOTALL)
_TBODY = re.compile(r"<tbody>(.*?)</tbody>", re.DOTALL)
_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.DOTALL)
_CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.DOTALL)
_TAG = re.compile(r"<[^>]+>")
# Link texts run to the next "</a>": kworb does not escape them ("u + me = <3" on 2026-09-01).
_ARTIST = re.compile(r'<a href="\.\./artist/[^"]+\.html">(.*?)</a>')
_TRACK = re.compile(r'<a href="\.\./track/([A-Za-z0-9]{22})\.html">(.*?)</a>')
# The first seven columns of every kworb daily page read (2019 to 2026): position, movement,
# artist and title, days on chart, peak, times at peak, streams.
_KWORB_COLUMNS = ["Pos", "P+", "Artist and Title", "Days", "Pk", "(x?)", "Streams"]
# kworb's movement column (P+, digits written N) as Spotify's trend values. Spotify does not
# tell a re-entry from a new entry: the 17 rows kworb marks "RE" on the US chart of 2021-12-18
# are all NEW_ENTRY in Spotify's file.
_KWORB_TRENDS = {"=": "SAME_POSITION", "+N": "MOVE_UP", "-N": "MOVE_DOWN", "NEW": "NEW_ENTRY",
                 "RE": "NEW_ENTRY"}


def kworb_url(region: str) -> str:
    return f"https://kworb.net/spotify/country/{region}_daily.html"


@dataclass(frozen=True)
class Window:
    """What a selection asks for: chart days ``start``..``end``, these regions and charts."""

    start: date
    end: date
    regions: tuple[str, ...]
    charts: tuple[str, ...]

    def days(self) -> Iterator[date]:
        day = self.start
        while day <= self.end:
            yield day
            day += timedelta(days=1)


def parse_window(selection: Mapping[str, Any]) -> Window:
    """The selection's ``start_day``, ``end_day``, ``regions`` and ``charts``, checked once: a
    missing key raises, and so does a region outside ``REGIONS`` or a chart no route serves."""
    window = Window(date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"]),
                    tuple(selection["regions"]), tuple(selection["charts"]))
    if window.start > window.end:
        raise ValueError(f"start_day {window.start} is after end_day {window.end}")
    unchecked = sorted(set(window.regions) - REGIONS.keys())
    if unchecked:
        raise ValueError(f"regions {unchecked} are not served: only {sorted(REGIONS)} were checked "
                         "against the charts Spotify printed (see the card)")
    unknown = sorted(set(window.charts) - CHART_RANKS.keys())
    if unknown:
        raise ValueError(f"charts {unknown} are not Spotify daily charts {sorted(CHART_RANKS)}")
    if "viral50" in window.charts and window.end > KAGGLE_LAST_DAY:
        raise ValueError(f"no route serves viral50 after {KAGGLE_LAST_DAY}: end that window there")
    return window


class UnreadableCopy(ValueError):
    """A Wayback copy that is not the kworb page this Adapter reads: a Gap, not Records."""


def kaggle_rows(member: IO[bytes], window: Window) -> Iterator[list[str]]:
    """The rows of Kaggle's ``charts.csv`` (the zip member, open) that ``window`` selects, as
    the file writes them, after checking its header."""
    names = {REGIONS[code] for code in window.regions}
    first, last = window.start.isoformat(), window.end.isoformat()
    reader = csv.reader(io.TextIOWrapper(member, encoding="utf-8", newline=""))
    header = next(reader)
    if header != KAGGLE_HEADER:
        raise ValueError(f"Kaggle {KAGGLE_MEMBER} header is {header}, not {KAGGLE_HEADER}")
    for row in reader:
        # All 26 M rows pass here (about 30 s a run); ISO dates compare as strings.
        if row[5] in names and row[6] in window.charts and first <= row[2] <= last:
            yield row


def read_kaggle(path: Path, window: Window) -> Iterator[dict[str, Any]]:
    """The payloads of the rows of Kaggle's zip at ``path`` that ``window`` selects. The zip is a
    fixed, verified download, so a row that breaks its format raises."""
    codes = {REGIONS[code]: code for code in window.regions}
    with zipfile.ZipFile(path) as archive, archive.open(KAGGLE_MEMBER) as member:
        for title, rank, day, artist, url, region, chart, trend, streams in kaggle_rows(member, window):
            track = _TRACK_URL.fullmatch(url)
            if track is None or trend not in KAGGLE_TRENDS:
                raise ValueError(f"Kaggle row {day} {region} {chart} #{rank}: url {url!r}, trend {trend!r}")
            yield {"date": date.fromisoformat(day).isoformat(), "region": codes[region], "chart": chart,
                   "rank": int(rank), "track": title, "artist": artist,
                   "streams": int(streams) if streams else None, "track_id": track[1], "trend": trend}


@dataclass(frozen=True)
class KworbPage:
    day: date
    region: str
    rows: list[dict[str, Any]]


def parse_kworb(body: bytes) -> KworbPage:
    """One copy of kworb's daily Top 200 page: its chart date, region and rows."""
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UnreadableCopy("not UTF-8") from error
    title, head, rows = _KWORB_TITLE.search(text), _THEAD.search(text), _TBODY.search(text)
    if title is None or head is None or rows is None:
        raise UnreadableCopy("no chart title or table")
    region = {name: code for code, name in REGIONS.items()}.get(title[1])
    if region is None:
        raise UnreadableCopy(f"region {title[1]!r}")
    columns = [_text(cell) for cell in _CELL.findall(head[1])]
    if columns[:len(_KWORB_COLUMNS)] != _KWORB_COLUMNS:
        raise UnreadableCopy(f"columns {columns}")
    day = date(int(title[2]), int(title[3]), int(title[4]))
    parsed = [_kworb_row(cells, day, region) for cells in map(_CELL.findall, _ROW.findall(rows[1]))]
    ranks = [row["rank"] for row in parsed]
    if not parsed or len(set(ranks)) != len(ranks):
        raise UnreadableCopy(f"{len(parsed)} rows, {len(ranks) - len(set(ranks))} repeated ranks")
    return KworbPage(day, region, parsed)


def _kworb_row(cells: list[str], day: date, region: str) -> dict[str, Any]:
    if len(cells) < len(_KWORB_COLUMNS):
        raise UnreadableCopy(f"row of {len(cells)} cells")
    rank, moved, streams = _text(cells[0]), _text(cells[1]), _text(cells[6]).replace(",", "")
    track = _TRACK.search(cells[2])
    artists = _ARTIST.findall(cells[2])
    trend = _KWORB_TRENDS.get(re.sub(r"\d+", "N", moved))
    if not rank.isdigit() or not streams.isdigit() or track is None or not artists or trend is None:
        raise UnreadableCopy(f"row {[_text(cell) for cell in cells[:7]]}")
    # kworb prints "Lead - Title" and, in later years, "(w/ Featured)" after it: every artist it
    # links, joined as Kaggle joins a track's artists.
    return {"date": day.isoformat(), "region": region, "chart": "top200", "rank": int(rank),
            "track": html.unescape(track[2]), "artist": ", ".join(map(html.unescape, artists)),
            "streams": int(streams), "track_id": track[1], "trend": trend}


def _text(cell: str) -> str:
    return html.unescape(_TAG.sub("", cell)).strip()


class SpotifyChartsDailyAdapter:
    """Kaggle rows open at the end of the next UTC day, or at an earlier kworb copy that prints
    them; kworb rows, where Kaggle has none, at their copy's capture."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        window = parse_window(self.selection)
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=window.end.isoformat())
        # logical_key -> the Record that opens first; about 900 thousand for global and US over
        # the Kaggle years.
        held: dict[str, Record] = {}
        # Kaggle rows a kworb copy prints otherwise -> that copy: Kaggle holds a later version.
        revised: dict[str, str] = {}
        if "kaggle" in self.selection:
            self._kaggle(recorder, held, window)
        # The Archive's listings are the evidence of which captures existed and were picked:
        # listed in the Adapter-run Manifest with the copies.
        for listing in self.selection["listings"]:
            try:
                recorder.load(listing)
            except FileNotFoundError:
                recorder.gap(listing, "capture_missing")
        for name in self.selection["copies"]:
            self._kworb(recorder, held, revised, window, name)
        for key, name in revised.items():
            day = key.split("|", 1)[0]
            del held[key]
            recorder.gap(name, f"revised_after_print:{key}", time_range=(day, day))
        # A copy the listing names that the Archive would not serve whole (acquire.py).
        for url in self.selection["unserved"]:
            recorder.gap(url, "copy_not_served")
        for key in sorted(held):
            recorder.record(held[key])
        _missing(recorder, [*held, *revised], window)
        return recorder.finish()

    def _kaggle(self, recorder: RunRecorder, held: dict[str, Record], window: Window) -> None:
        """Kaggle's rows, each opening at the end of the UTC day after its chart date."""
        try:
            listed = recorder.load(self.selection["kaggle"])
            manifest = json.loads(listed.path.read_bytes())
            archive = recorder.capture(load_listed_capture(
                self.raw_root, manifest["path"], url=manifest["url"], sha256=manifest["sha256"],
                size=manifest["bytes"], captured_at=listed.captured_at, content_type="application/zip"))
        except FileNotFoundError:               # the manifest or the zip it lists
            recorder.gap(self.selection["kaggle"], "capture_missing")
            return
        # One provenance and one evidence per chart date, shared by its rows: a backfill holds
        # about 900 thousand of them.
        provenance = {"url": archive.url}
        evidence: dict[str, tuple[datetime, AvailabilityEvidence]] = {}
        for row in read_kaggle(archive.path, window):
            day = row["date"]
            if day not in evidence:
                reference = (f"{archive.locator}#sha256={archive.sha256};chart_date={day};"
                             "open=end_of_next_utc_day")
                evidence[day] = (end_of_day(date.fromisoformat(day) + timedelta(days=1), "UTC"),
                                 AvailabilityEvidence("day", "source_declared_time", reference,
                                                      source_local_zone="UTC"))
            opened, because = evidence[day]
            record = _record(row, opened, because, provenance, KAGGLE_TAG)
            if record.logical_key in held:
                raise ValueError(f"Kaggle holds {record.logical_key} twice")
            held[record.logical_key] = record

    def _kworb(self, recorder: RunRecorder, held: dict[str, Record], revised: dict[str, str],
               window: Window, name: str) -> None:
        """One kworb copy, dated by the capture the Archive served: it opens Kaggle's rows of its
        chart earlier when it prints their rank and streams, and gives its own rows where Kaggle
        has none. A row another capture opens no later is not replaced."""
        try:
            served = recorder.load(name).url
            page = parse_kworb(read_copy(recorder.load, name))
        except FileNotFoundError:
            recorder.gap(name, "capture_missing")
            return
        except UnreadableCopy as error:
            recorder.gap(name, f"copy_unreadable:{error}")
            return
        if (not window.start <= page.day <= window.end or page.region not in window.regions
                or "top200" not in window.charts):
            return
        opened = copy_time(served)
        evidence = AvailabilityEvidence("exact", "exact_payload_capture", served)
        # Kaggle's row printed in this copy: the copy proves when it was public, nothing more.
        dated = AvailabilityEvidence("exact", "exact_payload_capture", f"{served}#same_rank_and_streams")
        provenance = {"url": served}
        for row in page.rows:
            key = f"{row['date']}|{row['region']}|{row['chart']}|{row['rank']}"
            prior = held.get(key)
            if prior is not None and prior.license_tag == KAGGLE_TAG:
                # Kaggle's years: kworb's ranks and streams equal Spotify's, but its track ids are
                # kworb's own (21 of 200 differ on the US chart of 2021-12-18) and its artists
                # often the lead only, so its values never replace Kaggle's. A copy of the time
                # that prints other streams shows Kaggle's value is a later version (as the UK's
                # 2017 recount showed itself): the row is withheld as a Gap.
                if prior.payload["streams"] != row["streams"]:
                    revised.setdefault(key, name)
                elif opened < prior.available_at:
                    held[key] = replace(prior, available_at=opened, availability=dated)
                continue
            if prior is None or opened < prior.available_at:
                held[key] = _record(row, opened, evidence, provenance, KWORB_TAG)


def _record(row: dict[str, Any], opened: datetime, evidence: AvailabilityEvidence,
            provenance: dict[str, str], license_tag: str) -> Record:
    key = f"{row['date']}|{row['region']}|{row['chart']}|{row['rank']}"
    return Record(record_id=f"{SOURCE_ID}:{key}:1", source_id=SOURCE_ID, archetype=ARCHETYPE,
                  logical_key=key, vintage_key="1", native_order=row["date"], available_at=opened,
                  availability=evidence, payload_kind="row", payload=row, provenance=provenance,
                  license_tag=license_tag)


def _missing(recorder: RunRecorder, keys: list[str], window: Window) -> None:
    """A Gap for each selected chart day with no row, and for each rank below the chart's size
    missing from a chart day that has rows (Kaggle lacks a few: 2017-07-20 global Top 200 has
    no #5, #13, #30 or #39). ``keys`` are the rows found, withheld ones included: they have their
    own Gap."""
    ranks: dict[str, set[int]] = {}
    for key in keys:
        label, rank = key.rsplit("|", 1)
        ranks.setdefault(label, set()).add(int(rank))
    for day in window.days():
        for region in window.regions:
            for chart in window.charts:
                label = f"{day}|{region}|{chart}"
                found = ranks.get(label)
                if found is None:
                    recorder.gap(None, f"chart_not_captured:{label}", time_range=(str(day), str(day)))
                    continue
                for rank in sorted(set(range(1, CHART_RANKS[chart] + 1)) - found):
                    recorder.gap(None, f"rank_missing:{label}|{rank}", time_range=(str(day), str(day)))
