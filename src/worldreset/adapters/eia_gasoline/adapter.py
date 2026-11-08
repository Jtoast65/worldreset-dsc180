"""EIA weekly retail gasoline prices from EIA's data browser workbooks (see README.md).

One Record per series and survey week (the Monday EIA collects prices on), visible when that
week's prices were released: 17:00 New York for weeks before 2025-04-07, 10:00 from then on. The
release day is the calendar's (the survey Monday, or the next business day after a holiday; from
2025-04-07 the business day after that) unless the copies of the workbook show a later one:

- the first copy that carries the week has it as its latest week: the later of the copy's
  "Release Date" cell and the calendar day. The cell only ever moves a week later (2022-06-27 came
  out on 6/29/2022), never earlier: on four holiday weeks of 2019-2020 it names the holiday Monday
  although the file came out the next day.
- the week first appears in a copy whose latest week is a later one (EIA published 2022-06-20
  together with 2022-06-27, on 2022-06-29), and the Archive's listing shows a file without the
  week still served on a day after the calendar day: that copy's Release Date cell.

A selection:

    {"file": "pswrgvwall.xls", "copies": ["wayback/20250408150102/pswrgvwall.xls", ...],
     "listing": "wayback/cdx-20170101-20260907.json", "start_day": "2017-01-01", "end_day": "2026-08-31"}

``file`` is today's workbook, read for the values (EIA does not revise these prices); ``copies``
are earlier captures of the same workbook, read only for their release dates; ``listing`` is the
Archive's list of every capture of it, revisits included. A per-series workbook
(``EMM_EPMR_PTE_NUS_DPGw.xls``) has the same layout and serves the sample.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.calendar import nth_business_day_from, selected_days
from worldreset.adapters._eia.dnav import read_workbook, unit_of
from worldreset.adapters._eia.wayback import copy_time, read_listing
from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local

SOURCE_ID = "eia-gasoline"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-gasoline-v2"      # raise it whenever a parsing or time rule changes
# From the week of 2025-04-07 EIA releases the survey on Tuesday at 10:00 instead of Monday at 17:00.
TUESDAY_RELEASES_FROM = date(2025, 4, 7)
SURVEY_TIME = time(8, 0)                 # EIA collects the prices as of 8:00 Monday
CALENDAR = "release_day_from_calendar"
LATER_WEEK = "release_day_from_later_week"


def release_time(week: date) -> time:
    return time(10, 0) if week >= TUESDAY_RELEASES_FROM else time(17, 0)


def calendar_release_day(week: date) -> date:
    """The release day the published schedule implies for a survey week: its Monday's first
    business day (17:00 era), or the business day after that (Tuesday era)."""
    return nth_business_day_from(week, 2 if week >= TUESDAY_RELEASES_FROM else 1)


@dataclass(frozen=True)
class Copy:
    """One copy of the workbook: when it was captured (by the Archive, or by us for today's),
    where from, its "Release Date" cell and its latest week."""
    captured: datetime
    url: str
    release: date
    latest: date


@dataclass(frozen=True)
class Release:
    day: date
    reference: str
    flag: str | None


class EiaGasolineAdapter:
    """Read today's workbook for the values, every copy and the listing for the release days."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start, self.end = selected_days(self.selection)
        if "copies" in self.selection and "listing" not in self.selection:
            # Without the listing a week released late with a later one opens on its calendar day.
            raise ValueError("copies need the Archive listing that checks them (acquire.py writes both)")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        try:
            main = recorder.load(self.selection["file"])
            book = read_workbook(main.path)
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(self.selection["file"], f"capture_unavailable:{type(error).__name__}")
            return recorder.finish()
        # Today's workbook counts as a copy: it carries every week it prints, so each week has a
        # first copy that carries it.
        copies = [Copy(main.captured_at, main.url, book.release_date, max(book.latest.values()))]
        for filename in self.selection.get("copies", []):
            try:
                capture = recorder.load(filename)
                copy = read_workbook(capture.path)
                captured = copy_time(capture.url)
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(filename, f"copy_unavailable:{type(error).__name__}")
                continue
            copies.append(Copy(captured, capture.url, copy.release_date, max(copy.latest.values())))
        copies.sort(key=lambda copy: copy.captured)
        served: list[tuple[datetime, datetime]] = []
        if "listing" in self.selection:
            try:
                served = files_served(read_listing(recorder.load(self.selection["listing"]).path))
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(self.selection["listing"], f"listing_unavailable:{type(error).__name__}")
                return recorder.finish()
        weeks = {week for series in book.series for week, _ in series.points
                 if self.start <= week <= self.end}
        releases = {week: release_of(week, copies, served, main.url) for week in weeks}
        blank = 0
        for series in book.series:
            for week, value in series.points:
                if not self.start <= week <= self.end:
                    continue
                if value is None:
                    blank += 1            # not printed for that week: no Record
                    continue
                recorder.record(price_record(series.key, series.name, week, value, main, releases[week]))
        evidence = Counter(release.flag or "stated" for release in releases.values())
        return recorder.finish(extras={"blank_cells_in_range": blank,
                                       "weeks_by_release_day_evidence": dict(sorted(evidence.items()))})


def files_served(listing: list[tuple[datetime, str, str]]) -> list[tuple[datetime, datetime]]:
    """Each time the Archive found the workbook (a capture or a revisit), with the time it first
    found that same file: (capture time, first time of its digest)."""
    found = [(when, digest) for when, digest, status in listing if status in ("200", "-")]
    first: dict[str, datetime] = {}
    for when, digest in found:
        first.setdefault(digest, when)
    return [(when, first[digest]) for when, digest in found]


def release_of(week: date, copies: list[Copy], served: list[tuple[datetime, datetime]],
               main_url: str) -> Release:
    """The week's release day and its evidence (see the module docstring); ``copies`` in capture
    order, today's workbook among them."""
    calendar = calendar_release_day(week)
    first = next(copy for copy in copies if copy.latest >= week)
    # A file the Archive first found before the week's survey cannot carry the week, so each time
    # it was still served shows the week was not out yet. Only times before the first copy with
    # the week count: a stale file seen after it is a cache, not a later release.
    survey = at_local(week, SURVEY_TIME, ZONE)
    absent = max((when for when, made in served if made < survey and when < first.captured), default=None)
    stated = f"{first.url}#release_date={first.release.isoformat()}"
    if first.latest == week:
        release = Release(first.release, stated, None)
    elif absent is not None and absent.astimezone(ZoneInfo(ZONE)).date() > calendar:
        release = Release(first.release, f"{stated};week_absent_at={absent:%Y%m%d%H%M%S}", LATER_WEEK)
    else:
        release = None
    if release is None or release.day < calendar:
        return Release(calendar, f"{main_url}#week={week.isoformat()};{CALENDAR}", CALENDAR)
    return release


def price_record(key: str, name: str, week: date, value: str, capture: CapturedArtifact,
                 release: Release) -> Record:
    """One series in one survey week."""
    logical = f"{key}:{week.isoformat()}"
    return Record(
        record_id=f"{SOURCE_ID}:{logical}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=logical, vintage_key="published", native_order=None,
        available_at=at_local(release.day, release_time(week), ZONE),
        availability=AvailabilityEvidence("exact", "source_declared_time", release.reference),
        payload_kind="weekly_price",
        payload={"series": key, "name": name, "week": week.isoformat(), "value": value,
                 "unit": unit_of(name), "release_day": release.day.isoformat(), "flag": release.flag},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        observed_at=at_local(week, SURVEY_TIME, ZONE),
    )
