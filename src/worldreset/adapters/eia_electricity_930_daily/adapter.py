"""EIA-930 daily electricity demand from the Hourly Electric Grid Monitor workbooks (see README.md).

One Record per respondent (a balancing authority, a region or US48) and local day: EIA's daily
demand total from the workbook's ``Published Daily Data`` sheet, and from its ``Published Hourly
Data`` sheet the day's peak hourly demand with the UTC end of that hour and how many hours EIA
imputed or adjusted. A selection names the workbooks by respondent file name, the day range and,
optionally, six-month files (checked and listed, not read into Records yet):

    {"respondents": ["Region_US48", "AVA"], "start_day": "2025-03-07", "end_day": "2025-03-11",
     "six_month": ["sixmonth/EIA930_BALANCE_2025_Jan_Jun.csv"]}

EIA's reference tables give each balancing authority's activation and retirement dates; days
outside them were never published, so they are not asked for.

The workbooks are today's snapshot of every hour since July 2015, so each value is the current
one, not the first print (flag ``revised_not_first_print``). A day is visible the next day at
10:00 New York, when EIA's About page says yesterday's daily demand is out. EIA held back every
value of ten balancing authorities for two days until early 2018 (its 2016 user guide); their days
through 2018-02-04 open a day later.
"""

from __future__ import annotations

import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters._eia import LICENSE_TAG, ZONE
from worldreset.adapters._eia.dnav import printed
from worldreset.adapters._eia.grid930 import (
    SIX_MONTH_FAMILIES,
    DailyRow,
    HourlyRow,
    daily_rows,
    day_hours,
    hourly_rows,
    respondent_lives,
    six_month_header,
)
from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local

SOURCE_ID = "eia-electricity-930-daily"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-electricity-930-daily-v2"      # raise it whenever a parsing or time rule changes
DAILY_TIME = time(10, 0)
# EIA's About page for the Grid Monitor, today and in its 2021 Wayback copy: "yesterday's daily
# demand data are typically available by 10:00 a.m. eastern time today".
ABOUT_URL = "https://www.eia.gov/electricity/930-content/about.html"
ABOUT_COPY = "20211020025902"
# EIA's EIA-930 user guide of 2016-07-14, which the Archive served unchanged from 2016-12-25 to
# 2017-06-10: "Data Temporarily Withheld: ... ten BAs for which data is withheld for two days.
# Data for the following BAs for two days ago (1 am to midnight local time) become available after
# 8:30 am eastern time today". Regions and US48 included them on time. The guide that replaced it
# (its only copy is Wayback 20190102045237; it prints "January 11, 2018", its PDF was created
# 2018-02-05) has no such section, so the rule holds through 2018-02-04: late, never early.
GUIDE_URL = "http://www.eia.gov/beta/realtime_grid/docs/UserGuideAndKnownIssues.pdf"
GUIDE_COPY = "20161225045028"
NEW_GUIDE_URL = "https://www.eia.gov/realtime_grid/docs/userguide-knownissues.pdf"
NEW_GUIDE_COPY = "20190102045237"
WITHHELD = frozenset({"AEC", "DOPD", "GVL", "HST", "NSB", "PGE", "SCL", "TAL", "TIDC", "TPWR"})
WITHHELD_THROUGH = date(2018, 2, 4)
REFERENCE_FILE = "reference/EIA930_Reference_Tables.xlsx"
ABOUT_FILE = "evidence/about.html"
ABOUT_COPY_FILE = f"wayback/{ABOUT_COPY}/about.html"
GUIDE_FILE = f"wayback/{GUIDE_COPY}/UserGuideAndKnownIssues.pdf"
NEW_GUIDE_FILE = f"wayback/{NEW_GUIDE_COPY}/userguide-knownissues.pdf"
FLAG = "revised_not_first_print"


def workbook_file(respondent: str) -> str:
    return f"gridmonitor/{respondent}.xlsx"


def withheld(respondent: str, day: date) -> bool:
    return respondent in WITHHELD and day <= WITHHELD_THROUGH


def release_day(respondent: str, day: date) -> date:
    """The New York day whose 10:00 release first shows ``respondent``'s local ``day``."""
    return day + timedelta(2 if withheld(respondent, day) else 1)


def evidence_files(respondents: list[str], start: date) -> list[str]:
    """The captures the time rules rest on: the About page and its 2021 copy, and, when a withheld
    balancing authority's days through 2018-02-04 are selected, the 2016 user guide (the rule) and
    the guide that replaced it (its end)."""
    guide = start <= WITHHELD_THROUGH and not WITHHELD.isdisjoint(respondents)
    return [ABOUT_FILE, ABOUT_COPY_FILE, *([GUIDE_FILE, NEW_GUIDE_FILE] if guide else [])]


def selected_days(selection: dict[str, Any]) -> tuple[date, date]:
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    if end < start:
        raise ValueError("end_day is before start_day")
    return start, end


def _family(filename: str) -> str:
    name = Path(filename).name
    for family in SIX_MONTH_FAMILIES:
        if name.startswith(f"EIA930_{family}_"):
            return family
    raise ValueError(f"not a six-month file name: {filename}")


class EiaElectricity930DailyAdapter:
    """Read each selected workbook and emit one Record per respondent and local day."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.respondents = list(self.selection["respondents"])
        self.start, self.end = selected_days(self.selection)
        if not self.respondents:
            raise ValueError("a selection names at least one respondent")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        days = [self.start + timedelta(n) for n in range((self.end - self.start).days + 1)]
        # The periods are the 10:00 releases, not the local days: a withheld authority's day opens
        # with the next day of everyone else, so a Gap holds the frontier before its release.
        releases = sorted({release_day(name, day) for name in self.respondents for day in days})
        recorder.window({release.isoformat(): at_local(release, DAILY_TIME, ZONE) for release in releases})
        # The evidence pages are read so the Manifest lists them; one missing changes no gate, but
        # the run can no longer show what its gates rest on, so it is a Gap.
        for filename in evidence_files(self.respondents, self.start):
            try:
                recorder.load(filename)
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(filename, f"capture_unavailable:{type(error).__name__}")
        self._check_six_month(recorder)
        lives = self._lives(recorder)
        if lives is None:
            return recorder.finish()
        unknown = [name for name in self.respondents if name not in lives]
        if unknown:
            raise ValueError(f"not a balancing authority or region in EIA's reference tables: {unknown}")
        for name in self.respondents:
            first, last = lives[name]
            alive = [day for day in days if first <= day <= last]
            if alive:
                self._read(recorder, name, alive)
        return recorder.finish()

    def _lives(self, recorder: RunRecorder) -> dict[str, tuple[date, date]] | None:
        """Each respondent's first and last day from EIA's reference tables; None (after a Gap)
        when they cannot be read, since then no day can be asked for."""
        opened = _open_workbook(recorder, REFERENCE_FILE, None)
        if opened is None:
            return None
        capture, book = opened
        try:
            return respondent_lives(book)
        except (ValueError, TypeError) as error:
            recorder.gap(capture.locator, f"layout_unrecognised:{error}")
            return None
        finally:
            book.close()

    def _read(self, recorder: RunRecorder, name: str, days: list[date]) -> None:
        """One respondent's Records over the days of its life in the window; a day its daily sheet
        lacks is a Gap, a day listed without demand a raw-only row."""
        opens = release_day(name, days[0]).isoformat()
        opened = _open_workbook(recorder, workbook_file(name), opens)
        if opened is None:
            return
        capture, book = opened
        try:
            daily = {row.local_date: row for row in daily_rows(book)}
            by_end = {row.utc_end: row for row in hourly_rows(book)}
        except (ValueError, TypeError) as error:
            recorder.gap(capture.locator, f"layout_unrecognised:{error}", period=opens)
            return
        finally:
            book.close()
        for day in days:
            row = daily.get(day)
            period = release_day(name, day).isoformat()
            if row is None:
                recorder.gap(f"{capture.locator}#{name}:{day}", "day_not_in_workbook", period=period)
            elif row.demand is None:
                recorder.raw_only_row(f"{capture.locator}#{row.respondent}:{day}",
                                      "no_demand_published", period=period)
            else:
                recorder.record(day_record(name, row, day_hours(row, by_end), capture))

    def _check_six_month(self, recorder: RunRecorder) -> None:
        """Load each six-month file and check its header; interchange and sub-region Records are
        on hold, so the files are only listed in the Manifest."""
        for filename in self.selection.get("six_month", []):
            try:
                capture = recorder.load(filename)
                with capture.path.open(encoding="utf-8-sig") as stream:
                    six_month_header(_family(filename), stream.readline())
            except (OSError, ValueError) as error:
                recorder.gap(filename, f"six_month_file_unusable:{type(error).__name__}")


def _open_workbook(recorder: RunRecorder, filename: str,
                   period: str | None) -> tuple[CapturedArtifact, Any] | None:
    """Load a workbook capture and open it; a missing or unreadable one is a Gap (None)."""
    try:
        capture = recorder.load(filename)
        return capture, openpyxl.load_workbook(capture.path, read_only=True, data_only=True)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        # BadZipFile: bytes that are no workbook, such as eia.gov's HTML error page.
        recorder.gap(filename, f"capture_unavailable:{type(error).__name__}", period=period)
        return None


def _peak(hours: list[HourlyRow]) -> tuple[float | None, datetime | None]:
    """The day's highest hourly demand (EIA's adjusted value where the sheet has one) and the UTC
    end of that hour; the first such hour on a tie."""
    best: tuple[float | None, datetime | None] = (None, None)
    for hour in sorted(hours, key=lambda row: row.utc_end):
        value = hour.adjusted if hour.adjusted is not None else hour.demand
        if value is not None and (best[0] is None or value > best[0]):
            best = (value, hour.utc_end)
    return best


def _evidence(name: str, day: date) -> AvailabilityEvidence:
    rule = (f"https://web.archive.org/web/{GUIDE_COPY}/{GUIDE_URL}#data_temporarily_withheld;"
            "gate=two_days_later_10:00_eastern" if withheld(name, day)
            else f"{ABOUT_URL}#yesterdays_daily_demand_by_10:00_eastern")
    return AvailabilityEvidence("exact", "source_declared_time", f"{rule};local_date={day.isoformat()}")


def day_record(name: str, row: DailyRow, hours: list[HourlyRow], capture: Any) -> Record:
    """The Record of workbook ``name``'s daily row and the hours its total sums."""
    peak, peak_hour = _peak(hours)
    has_flags = any(hour.adjusted is not None or hour.imputed is not None for hour in hours)
    logical = f"{row.respondent}:{row.local_date.isoformat()}"
    return Record(
        record_id=f"{SOURCE_ID}:{logical}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=logical, vintage_key="published", native_order=None,
        available_at=at_local(release_day(name, row.local_date), DAILY_TIME, ZONE),
        availability=_evidence(name, row.local_date),
        payload_kind="daily_demand",
        payload={"respondent": row.respondent, "local_date": row.local_date.isoformat(),
                 "time_zone": row.time_zone, "demand_mwh": printed(row.demand),
                 "peak_mw": printed(peak) if peak is not None else None,
                 "peak_hour_ending_utc": peak_hour.isoformat().replace("+00:00", "Z") if peak_hour else None,
                 "hours": len(hours),
                 "imputed_hours": sum(1 for hour in hours if hour.imputed is not None) if has_flags else None,
                 "adjusted_hours": sum(1 for hour in hours if hour.adjusted is not None
                                       and hour.adjusted != hour.demand) if has_flags else None,
                 "flag": FLAG},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
    )
