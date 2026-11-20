"""Rotten Tomatoes scores: one Record per film page state, from Wayback copies (see README.md).

``acquire.py`` saves, for each film the selection names, the Archive's listing of the film's page
and the last successful capture of each UTC day in the film's day windows. Each copy is read with
``film_page.read_page`` and dated by the capture the Archive served (``copy_time``); a copy whose
scores equal the film's previous copy's is not a new version. A copy that cannot be read, that
holds only part of the score block, whose saved Memento-Datetime names another time, or that the
Archive would not serve, is a Gap, and so is a window with no readable copy.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.rotten_tomatoes_scores.film_page import (
    AudienceNotInCopy,
    FilmScores,
    UnreadablePage,
    read_page,
)
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

SOURCE_ID = "rotten-tomatoes-scores"
ARCHETYPE = "web_page_snapshots"
# v2: the shared Wayback module (listing, last capture of each day, copies dated by the capture
# served, wire bytes kept); the page reader of film_page.py for every layout; unreadable copies
# and empty windows are Gaps.
# v3: the score-board's audience kind read from its link; a copy without the audience half and a
# copy whose Memento-Datetime names another time are Gaps.
ADAPTER_VERSION = "rotten-tomatoes-scores-v3"
LICENSE_TAG = "wayback-copy:rottentomatoes:scores-are-facts"
# The days this Source's page reader was checked against (README.md, "Page layouts"): a window
# outside them could meet a layout no reader knows, so a selection may not name one.
FIRST_DAY = date(2017, 1, 1)
LAST_DAY = date(2026, 8, 31)
_PAGE_URL = re.compile(r"https://www\.rottentomatoes\.com/m/([a-z0-9_-]+)")


@dataclass(frozen=True)
class Film:
    """One film the selection names: its page URL and the UTC day windows to read."""

    url: str
    windows: tuple[tuple[date, date], ...]

    @property
    def slug(self) -> str:
        return self.url.rsplit("/", 1)[1]

    @property
    def path(self) -> str:
        """The page's path on Rotten Tomatoes, e.g. ``m/oppenheimer_2023``: the logical key."""
        return f"m/{self.slug}"

    def covers(self, day: date) -> bool:
        return any(first <= day <= last for first, last in self.windows)


def parse_films(selection: Mapping[str, Any]) -> list[Film]:
    """The selection's ``films``, checked once: each a film page URL with ordered, disjoint
    ``days`` windows ``[first, last]`` inside FIRST_DAY..LAST_DAY, and no film twice."""
    films = []
    for entry in selection["films"]:
        if _PAGE_URL.fullmatch(entry["url"]) is None:
            raise ValueError(f"not a Rotten Tomatoes film page URL: {entry['url']!r}")
        windows = tuple((date.fromisoformat(first), date.fromisoformat(last)) for first, last in entry["days"])
        days = [day for window in windows for day in window]
        if not windows or days != sorted(days) or any(one[1] == other[0] for one, other in pairwise(windows)):
            raise ValueError(f"{entry['url']}: days must be ordered, disjoint [first, last] windows: {entry['days']}")
        if days[0] < FIRST_DAY or days[-1] > LAST_DAY:
            raise ValueError(f"{entry['url']}: days outside {FIRST_DAY}..{LAST_DAY}, where the page "
                             f"reader was checked: {entry['days']}")
        films.append(Film(entry["url"], windows))
    paths = [film.path for film in films]
    if len(set(paths)) != len(paths):
        raise ValueError(f"a film named twice: {paths}")
    return films


class RottenTomatoesScoresAdapter:
    """Each film's copies in capture order; a copy whose scores differ from the film's previous
    readable copy is a new version, open from its capture."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        films = parse_films(self.selection)
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root)
        for film, entry in zip(films, self.selection["films"], strict=True):
            # The listing is the evidence of which captures existed and were picked: listed in
            # the Adapter-run Manifest with the copies.
            try:
                recorder.load(entry["listing"])
            except FileNotFoundError:
                recorder.gap(entry["listing"], "capture_missing")
            for url in entry["unserved"]:
                day = f"{copy_time(url):%Y-%m-%d}"
                recorder.gap(url, "copy_not_served", time_range=(day, day))
            read: list[tuple[datetime, CapturedArtifact, FilmScores]] = []
            for name in entry["copies"]:
                try:
                    copy = recorder.load(name)
                    body = read_copy(recorder.load, name)
                    headers = json.loads(recorder.load(f"{name}.headers.json").path.read_text())
                except FileNotFoundError:
                    recorder.gap(name, "capture_missing")
                    continue
                taken = copy_time(copy.url)
                day = f"{taken:%Y-%m-%d}"
                # The Archive's own Memento-Datetime, saved with the copy, must name the capture
                # its URL names: two pieces of evidence for the one time the Record opens at.
                memento = headers.get("memento-datetime")
                if memento is None or parsedate_to_datetime(memento) != taken:
                    recorder.gap(name, f"copy_time_unconfirmed:{memento}", time_range=(day, day))
                    continue
                try:
                    read.append((taken, copy, read_page(body, film.path)))
                except AudienceNotInCopy:
                    recorder.gap(name, "audience_not_in_copy", time_range=(day, day))
                except UnreadablePage as error:
                    recorder.gap(name, f"copy_unreadable:{error}", time_range=(day, day))
            for first, last in film.windows:
                if not any(first <= taken.date() <= last for taken, _, _ in read):
                    recorder.gap(film.url, f"no_readable_capture:{first}..{last}",
                                 time_range=(first.isoformat(), last.isoformat()))
            previous: tuple[Any, ...] | None = None
            for taken, copy, scores in sorted(read, key=lambda item: item[0]):
                if scores.state() != previous:
                    recorder.record(_record(film, taken, copy, scores))
                previous = scores.state()
        return recorder.finish()


def _record(film: Film, taken: datetime, copy: CapturedArtifact, scores: FilmScores) -> Record:
    since = f"{taken:%Y-%m-%dT%H:%M:%SZ}"
    payload = {"path": film.path, **asdict(scores), "since": since}
    return Record(
        record_id=f"{SOURCE_ID}:{film.path}:{since}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=film.path, vintage_key=since, native_order=since, available_at=taken,
        availability=AvailabilityEvidence("exact", "exact_payload_capture", copy.url),
        payload_kind="score", payload=payload, provenance=copy.as_provenance(), license_tag=LICENSE_TAG)
