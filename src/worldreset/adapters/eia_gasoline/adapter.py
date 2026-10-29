"""EIA weekly retail gasoline prices from EIA's data browser workbooks (see README.md).

One Record per series and survey week (the Monday EIA collects prices on), visible when that
week's prices were released: the release day comes from the "Release Date" cell of an archived
copy of the workbook whose latest week is that week; the time is 17:00 New York for weeks before
2025-04-07 and 10:00 from then on. A week no copy names gets its release day from the calendar
(the survey Monday, or the next business day after a holiday; from 2025-04-07 the business day
after that), flagged ``release_day_from_calendar``. A selection:

    {"file": "pswrgvwall.xls", "copies": ["wayback/20250408150102/pswrgvwall.xls", ...],
     "start_day": "2017-01-01", "end_day": "2026-08-31"}

``file`` is today's workbook, read for the values (EIA does not revise these prices); ``copies``
are earlier captures of the same workbook, read only for their release dates. A per-series
workbook (``EMM_EPMR_PTE_NUS_DPGw.xls``) has the same layout and serves the sample.
"""

from __future__ import annotations

from datetime import date, time
from pathlib import Path
from typing import Any

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.calendar import nth_business_day_from
from worldreset.adapters._eia.dnav import Workbook, read_workbook, unit_of
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local

SOURCE_ID = "eia-gasoline"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-gasoline-v1"      # raise it whenever a parsing or time rule changes
# From the week of 2025-04-07 EIA releases the survey on Tuesday at 10:00 instead of Monday at 17:00.
TUESDAY_RELEASES_FROM = date(2025, 4, 7)


def selected_days(selection: dict[str, Any]) -> tuple[date, date]:
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    if end < start:
        raise ValueError("end_day is before start_day")
    return start, end


def release_time(week: date) -> time:
    return time(10, 0) if week >= TUESDAY_RELEASES_FROM else time(17, 0)


def calendar_release_day(week: date) -> date:
    """The release day the published schedule implies for a survey week: its Monday's first
    business day (17:00 era), or the business day after that (Tuesday era)."""
    return nth_business_day_from(week, 2 if week >= TUESDAY_RELEASES_FROM else 1)


class EiaGasolineAdapter:
    """Read today's workbook for the values and every copy for the release days."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start, self.end = selected_days(self.selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        # week -> (release day, the URL of the copy that states it)
        stated: dict[date, tuple[date, str]] = {}
        main: tuple[Workbook, Any] | None = None
        for filename in [self.selection["file"], *self.selection.get("copies", [])]:
            try:
                capture = recorder.load(filename)
                book = read_workbook(capture.path)
            except (OSError, ValueError, KeyError) as error:
                reason = "capture_unavailable" if filename == self.selection["file"] else "copy_unavailable"
                recorder.gap(filename, f"{reason}:{type(error).__name__}")
                continue
            if filename == self.selection["file"]:
                main = (book, capture)
            if book.latest:
                week = max(book.latest.values())
                prior = stated.get(week)
                if prior is None or book.release_date < prior[0]:
                    stated[week] = (book.release_date, capture.url)
        if main is None:
            return recorder.finish()
        book, capture = main
        blank = 0
        for series in book.series:
            for week, value in series.points:
                if not self.start <= week <= self.end:
                    continue
                if value is None:
                    blank += 1            # not printed for that week: no Record
                    continue
                recorder.record(price_record(series.key, series.name, week, value, capture,
                                             stated.get(week)))
        return recorder.finish(extras={"blank_cells_in_range": blank,
                                       "weeks_with_stated_release_day": len(stated)})


def price_record(key: str, name: str, week: date, value: str, capture: Any,
                 stated: tuple[date, str] | None) -> Record:
    """One series in one survey week; ``stated`` is the release day a copy states, if any."""
    if stated is not None:
        day, reference = stated[0], f"{stated[1]}#release_date={stated[0].isoformat()}"
        flag = None
    else:
        day = calendar_release_day(week)
        reference = f"{capture.url}#week={week.isoformat()};release_day_from_calendar"
        flag = "release_day_from_calendar"
    logical = f"{key}:{week.isoformat()}"
    return Record(
        record_id=f"{SOURCE_ID}:{logical}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=logical, vintage_key="published", native_order=None,
        available_at=at_local(day, release_time(week), ZONE),
        availability=AvailabilityEvidence("exact", "source_declared_time", reference),
        payload_kind="weekly_price",
        payload={"series": key, "name": name, "week": week.isoformat(), "value": value,
                 "unit": unit_of(name), "release_day": day.isoformat(), "flag": flag},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        observed_at=at_local(week, time(8, 0), ZONE),
    )
