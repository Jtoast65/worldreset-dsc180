"""Netflix weekly Top 10: one Record per week, list, rank and country (see README.md).

Netflix publishes its lists as two TSVs that each hold the whole history: ``all-weeks-global.tsv``
(four global lists a week) and ``all-weeks-countries.tsv`` (two lists a week for each country).
This Adapter reads the Wayback Machine's copies of them (``acquire.py``), one series per file and
each copy a whole snapshot of its table. A row's first version comes from the earliest copy that
holds it and opens when Netflix published the week; a later copy that changes the row is a new
version, open from that copy's capture.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Iterator, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Change, Snapshot, changes
from worldreset.adapters.wayback import copy_time, origin_last_modified, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "netflix-top10"
ARCHETYPE = "event_tables"
# v2: Wayback copies through the shared module, the countries file's old list names, whole-copy
# checks, first prints dated by the Tuesday rule.
ADAPTER_VERSION = "netflix-top10-v2"
LICENSE_TAG = "netflix:top10-public-download"
ZONE = "America/Los_Angeles"
# The launch post of 2021-11-16: "We will publish our new weekly 'Top 10 on Netflix' every
# Tuesday based on hours viewed from Monday to Sunday the previous week".
LAUNCH_POST = "https://about.netflix.com/en/news/new-top-10-on-netflix"
LAUNCH = date(2021, 11, 16)
FIRST_WEEK = date(2021, 7, 4)       # both files start here; the launch published 20 weeks at once
VIEWS_START = date(2023, 6, 18)     # the first week ranked by views (the launch post, updated 2023-06-20)
GLOBAL = "Global"
FILENAMES = {"global": "all-weeks-global.tsv", "countries": "all-weeks-countries.tsv"}

# The columns this Adapter reads; runtime and views are read when the layout has them.
COLUMNS = {"global": ("week", "category", "weekly_rank", "show_title", "season_title",
                      "weekly_hours_viewed", "cumulative_weeks_in_top_10"),
           "countries": ("country_name", "country_iso2", "week", "category", "weekly_rank",
                         "show_title", "season_title", "cumulative_weeks_in_top_10")}
# Every header each file has had in the copies read (README.md, "Layouts"). The Adapter reads
# only these: a copy with another header is kept by acquire (it may be whole) and is a Gap until
# someone has read the new layout and added it here.
HEADERS: dict[str, set[tuple[str, ...]]] = {
    "global": {
        COLUMNS["global"],
        ("week", "category", "weekly_rank", "show_title", "season_title", "weekly_hours_viewed",
         "runtime", "weekly_views", "cumulative_weeks_in_top_10", "is_staggered_launch",
         "episode_launch_details"),
        ("week", "category", "weekly_rank", "show_title", "season_title", "weekly_hours_viewed",
         "runtime", "weekly_views", "cumulative_weeks_in_top_10"),
    },
    "countries": {COLUMNS["countries"]},
}
LISTS = {"global": {"Films (English)", "Films (Non-English)", "TV (English)", "TV (Non-English)"},
         "countries": {"Films", "TV"}}
# Until the file of 2021-12-07 the countries file named its two lists "Films (English)" and
# "TV (English)" (the copy of 2021-11-30 05:10 UTC still does; the next, 2021-12-08 03:30 UTC,
# says "Films" and "TV", origin Last-Modified 2021-12-07 22:57 UTC). They were always each
# country's whole list (Colombia's launch "TV (English)" list holds Spanish-language shows), and
# the renamed file holds the same weeks, ranks and countries, so an old name is the same list.
# Keyed apart, every launch row would show twice and the renamed file's corrections (909 titles
# of the 37,600 launch rows) would open at the launch.
RENAMED = {"Films (English)": "Films", "TV (English)": "TV"}
# A country whose lists stop before the latest week: Russia's last week is 2022-02-27 (Netflix
# suspended its service there in March 2022). Every other country runs from FIRST_WEEK to the
# latest week of the copy.
LAST_WEEK = {"RU": date(2022, 2, 27)}
RANKS = 10

# A week's first version opens by Netflix's stated rule, not by a capture.
PUBLISHED_TUESDAY = AvailabilityEvidence("day", "source_declared_time", LAUNCH_POST, ZONE)


class UnreadableCopy(ValueError):
    """A copy that is not a table this Adapter reads: a Gap, never a snapshot."""


def published_day(week: date) -> date:
    """The Pacific day week ``week`` (its Sunday) was first published: the Tuesday after it, or
    the launch day for the weeks the launch published."""
    return max(week + timedelta(days=2), LAUNCH)


def week_gate(week: date) -> datetime:
    """When week ``week`` opens: the end of the day it was published, in Pacific time."""
    return end_of_day(published_day(week), ZONE)


def revised_not_first_print(week: date, written: datetime) -> bool:
    """True when the file a copy holds was written (``written``) more than a day after the Pacific
    day week ``week`` was first published (its Tuesday, or the launch day), so its values may
    already be revised ones. A copy captured days later of the file the Tuesday wrote is still
    that week's first print."""
    return (written.astimezone(ZoneInfo(ZONE)).date() - published_day(week)).days > 1


def parse_copy(body: bytes, series: str) -> dict[str, dict[str, Any]]:
    """The rows of one copy of ``series``' file, keyed ``week|list|rank|country``.

    Raises UnreadableCopy when the header lacks a column this Adapter reads, a line is short (the
    crawler cut some copies mid-row at 1 MiB), a value does not read, or a list lacks a rank:
    every list of a week holds ranks 1-10 once each. Whether the layout is one this Adapter has
    been checked against is the caller's question (``HEADERS``).
    """
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError as error:                 # a cut inside a character
        raise UnreadableCopy(str(error)) from error
    lines = csv.reader(io.StringIO(text, newline=""), delimiter="\t")
    header = tuple(next(lines, ()))
    if not set(COLUMNS[series]) <= set(header):
        raise UnreadableCopy(f"header {'|'.join(header)}")
    rows: dict[str, dict[str, Any]] = {}
    ranks: Counter[tuple[str, str, str]] = Counter()
    for cells in lines:
        if len(cells) != len(header):
            raise UnreadableCopy(f"line {lines.line_num} has {len(cells)} of {len(header)} fields")
        row = _row(dict(zip(header, cells, strict=True)), series, lines.line_num)
        key = f"{row['week']}|{row['category']}|{row['weekly_rank']}|{row['country']}"
        if key in rows:
            raise UnreadableCopy(f"{key} twice")
        rows[key] = row
        ranks[row["week"], row["category"], row["country"]] += 1
    if not rows:
        raise UnreadableCopy("no rows")
    short = sorted(group for group, count in ranks.items() if count != RANKS)
    if short:
        raise UnreadableCopy(f"{len(short)} lists without {RANKS} ranks, e.g. {'|'.join(short[0])}")
    return rows


def copy_problem(body: bytes, series: str) -> str | None:
    """Why the decoded ``body`` is not a whole copy of ``series``' file, or None when it is.

    ``acquire`` passes this to ``capture_copy`` as its completeness check. Besides what
    ``parse_copy`` checks, a whole copy holds every list of every week from FIRST_WEEK to its
    latest week, for every country it holds (``LAST_WEEK`` names the one that stopped). Both
    files are sorted (the global one newest week first, the countries one by country name, then
    newest week first), so a cut at a line boundary drops the oldest weeks and fails here; only a
    cut exactly between two countries passes, and the Adapter's check against the copy before
    catches that one.
    """
    try:
        rows = parse_copy(body, series)
    except UnreadableCopy as error:
        return str(error)
    held = {(row["country"], row["week"], row["category"]) for row in rows.values()}
    latest = max(date.fromisoformat(week) for _, week, _ in held)
    expected = {(country, week.isoformat(), category)
                for country in {country for country, _, _ in held}
                for week in _sundays(FIRST_WEEK, min(latest, LAST_WEEK.get(country, latest)))
                for category in LISTS[series]}
    if held != expected:
        odd = sorted(expected ^ held)
        return (f"{len(expected - held)} lists missing and {len(held - expected)} unexpected, "
                f"e.g. {'|'.join(odd[0])}")
    return None


def _row(cells: Mapping[str, str], series: str, number: int) -> dict[str, Any]:
    """One line's values. The countries file has no hours, runtime or views; the global file's
    runtime and views columns begin with the copies of 2023-06 and are empty for earlier weeks."""
    try:
        week = date.fromisoformat(cells["week"])
        rank = int(cells["weekly_rank"])
        cumulative = int(cells["cumulative_weeks_in_top_10"])
        hours = int(cells["weekly_hours_viewed"]) if series == "global" else None
        # Optional by layout: the columns exist only in the later global header.
        runtime = float(cells["runtime"]) if cells.get("runtime") else None
        views = int(cells["weekly_views"]) if cells.get("weekly_views") else None
    except ValueError as error:
        raise UnreadableCopy(f"line {number}: {error}") from error
    category = RENAMED.get(cells["category"], cells["category"]) if series == "countries" else cells["category"]
    if week.weekday() != 6 or week < FIRST_WEEK or category not in LISTS[series] or not 1 <= rank <= RANKS:
        raise UnreadableCopy(f"line {number}: week {week}, list {category!r}, rank {rank}")
    if not cells["show_title"]:
        raise UnreadableCopy(f"line {number}: no title")
    if series == "countries":
        country, country_name = cells["country_iso2"], cells["country_name"]
        if len(country) != 2 or not country.isupper() or not country_name:
            raise UnreadableCopy(f"line {number}: country {country!r}")
    else:
        country, country_name = GLOBAL, None
    return {
        "week": week.isoformat(), "category": category, "weekly_rank": rank, "country": country,
        "country_name": country_name, "show_title": cells["show_title"],
        # "N/A" is how the files say a film has no season.
        "season_title": None if cells["season_title"] == "N/A" else cells["season_title"],
        # Views and the runtime they are computed from were first published for week
        # 2023-06-18; a number a later file prints for an earlier week was never public in it.
        "hours_viewed": hours, "runtime": runtime if week >= VIEWS_START else None,
        "views": views if week >= VIEWS_START else None,
        "cumulative_weeks": cumulative,
    }


def _sundays(first: date, last: date) -> Iterator[date]:
    week = first
    while week <= last:
        yield week
        week += timedelta(days=7)


class NetflixTop10Adapter:
    """Each series' copies are walked in time order through ``snapshot_rows.changes``: a row new
    in a copy is a first version, a changed row a new version. A copy that is not a whole table
    is a Gap and is skipped, so a row never leaves."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root)
        # The Archive's listings are the evidence of which captures existed and were picked:
        # listed in the Adapter-run Manifest with the copies.
        for listing in self.selection["listings"]:
            try:
                recorder.load(listing)
            except FileNotFoundError:
                recorder.gap(listing, "capture_missing")
        for item in self.selection["incomplete"]:
            recorder.gap(item["copy"], f"copy_incomplete:{item['problem']}")
        for url in self.selection["unserved"]:
            recorder.gap(url, "copy_not_served")
        for series in self.selection["series"]:
            held: set[str] = set()
            for change in changes(self._snapshots(recorder, series)):
                # Every copy passed holds every list of the copy before it, ranks 1-10 each, so
                # no row leaves: a change is a new row or a changed one, never a deletion.
                first = change.key not in held
                held.add(change.key)
                recorder.record(_record(change, first=first))
            for week in self._weeks(series) - {key.split("|", 1)[0] for key in held}:
                recorder.gap(None, f"week_not_captured:{series}|{week}", time_range=(week, week))
        return recorder.finish()

    def _snapshots(self, recorder: RunRecorder, series: str) -> Iterator[Snapshot]:
        """The copies of ``series`` in the selection's (time) order, read one at a time: a
        countries copy holds up to half a million rows."""
        lists: set[tuple[str, str, str]] = set()      # of the last copy passed
        for name in self.selection["copies"][series]:
            try:
                capture = recorder.load(name)
                body = read_copy(recorder.load, name)
            except FileNotFoundError:
                recorder.gap(name, "capture_missing")
                continue
            try:
                header = tuple(body.split(b"\n", 1)[0].decode("utf-8-sig").split("\t"))
                if header not in HEADERS[series]:
                    raise UnreadableCopy(f"new layout: {'|'.join(header)}")
                rows = parse_copy(body, series)
            except UnreadableCopy as error:
                recorder.gap(name, f"copy_unreadable:{error}")
                continue
            # A copy cut at a line boundary between lists reads cleanly but lacks the lists after
            # the cut; it would delete their rows.
            now = {(row["week"], row["category"], row["country"]) for row in rows.values()}
            lost = sorted(lists - now)
            if lost:
                recorder.gap(name, f"copy_incomplete:{len(lost)} lists of the copy before are missing, "
                                   f"e.g. {'|'.join(lost[0])}")
                continue
            taken = copy_time(capture.url)
            # When the origin wrote the file the copy holds: its Last-Modified (every copy read
            # has one: a Tuesday about noon PT), else the capture, the latest it can be. A file
            # written before the day its newest week was published contradicts itself; its
            # Last-Modified would make its late first versions look like first prints.
            written = origin_last_modified(recorder.load, name) or taken
            newest = max(date.fromisoformat(week) for week, _, _ in now)
            if written.astimezone(ZoneInfo(ZONE)).date() < published_day(newest):
                recorder.gap(name, f"copy_written_before_its_weeks:Last-Modified {written.isoformat()}, "
                                   f"week {newest} published {published_day(newest)}")
                continue
            lists = now
            stamp = f"{taken:%Y-%m-%dT%H:%M:%SZ}"
            yield Snapshot(stamp, stamp, taken,
                           AvailabilityEvidence("exact", "exact_payload_capture", capture.url),
                           {**capture.as_provenance(), "file_written": written.isoformat()}, rows)

    def _weeks(self, series: str) -> set[str]:
        """The weeks the selection asks for: every week published by the end of its last capture
        day, or, in a sample, its ``filter`` weeks published by then."""
        last_day = date.fromisoformat(self.selection["windows"][-1][1])
        weeks = {week.isoformat() for week in _sundays(FIRST_WEEK, last_day) if week_gate(week).date() <= last_day}
        cut = self.selection.get("filter")      # only a sample's selection has one
        return weeks if cut is None else weeks & set(cut["weeks"])


def _record(change: Change, *, first: bool) -> Record:
    row, snapshot = dict(change.row), change.snapshot     # never a deletion (see run)
    week = date.fromisoformat(row["week"])
    gate = week_gate(week)
    if first:
        opened, availability = gate, PUBLISHED_TUESDAY
    else:
        # A copy taken on a week's own Tuesday may already change it; that version still waits
        # for the week to open.
        opened, availability = max(gate, snapshot.available_at), snapshot.availability
    payload = {**row, "since": snapshot.vintage_key,
               "revised_not_first_print": revised_not_first_print(
                   week, datetime.fromisoformat(snapshot.provenance["file_written"]))}
    return Record(
        record_id=f"{SOURCE_ID}:{change.key}:{snapshot.vintage_key}", source_id=SOURCE_ID,
        archetype=ARCHETYPE, logical_key=change.key, vintage_key=snapshot.vintage_key,
        native_order=snapshot.order, available_at=opened, availability=availability,
        payload_kind="row", payload=payload, provenance=dict(snapshot.provenance),
        license_tag=LICENSE_TAG)
