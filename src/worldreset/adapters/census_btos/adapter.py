"""Census Business Trends and Outlook Survey (BTOS), the AI questions (see README.md).

One Record per period x geography x question x answer: the estimate (percent of businesses) and
its standard error, under the question as first printed for that period. A selection:

    {"periods": ["202319", "202520", "202524"] | null,      # null: every period
     "levels": ["national", "sector", "state"],
     "files": {"ai_core": "files/AI Core Questions.xlsx", "national": "files/National.xlsx",
               "sector": ... | null, "state": ... | null, "supplement": ... | null},
     "copies": {"national": {"listing": "wayback-listings/National.xlsx.json",
                             "copies": {"<digest>": "wayback/<served>/National.xlsx"}}} ,
     "supplement_listing": "wayback-listings/AI_Supplement_Table_2026.xlsx.json" | null}
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.census_btos.sheets import (
    RELABEL,
    Row,
    core_rows,
    level_rows,
    percent,
    periods_in,
    publication_dates,
    supplement_rows,
)
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import read_listing
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "census-btos"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "census-btos-v1"      # raise it whenever a parsing or time rule changes
ZONE = "America/New_York"
LICENSE_TAG = "us-census:us-government-public-domain:cite-census-bureau"
LEVELS = ("national", "sector", "state")
FILES = {"national": "National.xlsx", "sector": "Sector.xlsx", "state": "State.xlsx"}
LAST_ORIGINAL = "202520"            # the last period of the original wording
FIRST_UPDATED = "202524"            # the first of the updated wording (released 2025-12-04)
# The AI rows were first published on 2023-10-26, with 202321: 202319 and 202320 open then.
AI_ROWS_FIRST_PUBLISHED = date(2023, 10, 26)
SUPPLEMENT_PERIOD = "202524-202603"
SWITCH = end_of_day(date(2025, 12, 3), ZONE)     # the updated wording's series began 2025-12-04


@dataclass(frozen=True)
class Copy:
    """One saved copy of a level file: today's capture or a Wayback copy, with its time."""

    time: datetime
    capture: CapturedArtifact
    wayback: bool


def question_key(question: str) -> str:
    return hashlib.sha1(question.encode()).hexdigest()[:10]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class CensusBtosAdapter:
    """Read the workbooks and copies a selection names; emit Records or Gaps."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.levels = [level for level in self.selection.get("levels", LEVELS) if level in LEVELS]

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root)
        files = self.selection.get("files", {})
        try:
            national = recorder.load(files["national"])
            published = publication_dates(national.path)
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(files.get("national"), f"publication_dates_unavailable:{type(error).__name__}")
            return recorder.finish()
        wanted = self.selection.get("periods")
        try:
            core = recorder.load(files["ai_core"])
            core_periods = [p for p in periods_in(core.path, "National Estimates")
                            if p <= LAST_ORIGINAL and (wanted is None or p in wanted)]
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(files.get("ai_core"), f"ai_core_unavailable:{type(error).__name__}")
            core, core_periods = None, []
        updated = [p for p, day in sorted(published.items())
                   if p >= FIRST_UPDATED and day is not None and (wanted is None or p in wanted)]
        for level in self.levels:
            copies = self._copies(recorder, level, files)
            if core is not None and core_periods:
                self._original(recorder, level, core, core_periods, published, copies)
            if updated:
                self._updated(recorder, level, updated, published, copies)
        if files.get("supplement"):
            self._supplement(recorder, files["supplement"])
        return recorder.finish(extras={"periods": sorted(set(core_periods) | set(updated))})

    # --- copies of a level file ----------------------------------------------------------

    def _copies(self, recorder: RunRecorder, level: str, files: dict[str, Any]) -> list[tuple[datetime, Copy | None]]:
        """Every capture of the level file, in time order: (time, the copy of its content, or
        None when that content was not saved). Today's capture is the last."""
        out: list[tuple[datetime, Copy | None]] = []
        saved = self.selection.get("copies", {}).get(level)
        if saved:
            try:
                rows = read_listing(recorder.load(saved["listing"]).path)
            except (OSError, ValueError) as error:
                recorder.gap(saved["listing"], f"copy_listing_unreadable:{level}:{type(error).__name__}")
                rows = []
            loaded: dict[str, Copy | None] = {}
            for row in rows:
                if row.statuscode != "200":
                    continue
                if row.digest not in loaded:
                    name = saved.get("copies", {}).get(row.digest)
                    try:
                        loaded[row.digest] = Copy(row.time, recorder.load(name), True) if name else None
                    except (OSError, ValueError):
                        loaded[row.digest] = None
                out.append((row.time, loaded[row.digest]))
        if files.get(level):
            try:
                today = recorder.load(files[level])
                out.append((today.captured_at, Copy(today.captured_at, today, False)))
            except (OSError, ValueError) as error:
                recorder.gap(files[level], f"level_file_unavailable:{level}:{type(error).__name__}")
        return sorted(out, key=lambda item: item[0])

    def _holds(self, copy: Copy, level: str, period: str, cache: dict[tuple[int, str], bool]) -> bool:
        key = (id(copy), period)
        if key not in cache:
            try:
                cache[key] = period in periods_in(copy.capture.path, "Response Estimates") and \
                    any(row.estimates for row in level_rows(copy.capture.path, level, [period]))
            except (OSError, ValueError, KeyError):
                cache[key] = False
        return cache[key]

    def _opening(self, level: str, period: str, day: date,
                 copies: list[tuple[datetime, Copy | None]],
                 cache: dict[tuple[int, str], bool], *, before: datetime | None = None,
                 ) -> tuple[datetime, AvailabilityEvidence, Copy | None] | None:
        """End of the publication day, unless a capture taken after it lacks the period: then
        the first capture after that which holds it (None when none does). Also the first copy
        holding the period. Only captures before ``before`` count."""
        public = end_of_day(day, ZONE)
        first: Copy | None = None
        lacking = False
        for when, copy in copies:
            if copy is None or (before is not None and when >= before):
                continue
            holds = self._holds(copy, level, period, cache)
            if holds and first is None:
                first = copy
            if when > public and not holds:
                lacking, first = True, None
            if lacking and holds:
                return (when, AvailabilityEvidence(
                    "exact", "exact_payload_capture",
                    f"{copy.capture.url}#first_capture_holding={period};after_capture_lacking_it;"
                    f"sha256={copy.capture.sha256}"), copy)
        if lacking:
            return None
        evidence = AvailabilityEvidence(
            "day", "source_declared_time",
            f"{FILES[level]}#Collection and Reference Dates;smpdt={period};"
            f"publication_date={day.isoformat()}", source_local_zone=ZONE)
        return public, evidence, first

    # --- the original wording (AI Core Questions.xlsx) -------------------------------------

    def _original(self, recorder: RunRecorder, level: str, core: CapturedArtifact,
                  periods: list[str], published: dict[str, date | None],
                  copies: list[tuple[datetime, Copy | None]]) -> None:
        try:
            rows = core_rows(core.path, level, periods)
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(core.locator, f"ai_core_unreadable:{level}:{type(error).__name__}")
            return
        cache: dict[tuple[int, str], bool] = {}
        for period in periods:
            day = published.get(period)
            if period < "202321":
                day = AI_ROWS_FIRST_PUBLISHED
            if day is None:
                recorder.gap(core.locator, f"no_publication_date:{period}")
                continue
            # Today's level files no longer hold the original wording: only copies taken
            # before the switch of 2025-12-04 tell whether a period was there.
            found = self._opening(level, period, day, copies, cache, before=SWITCH)
            if found is None:
                recorder.gap(core.locator, f"period_missing_from_capture_after_publication:{level}:{period}")
                continue
            opens, evidence, _ = found
            for row in rows:
                self._emit(recorder, level, row, period, "original", opens, evidence, core, day)

    # --- the updated wording (the level files) ---------------------------------------------

    def _updated(self, recorder: RunRecorder, level: str, periods: list[str],
                 published: dict[str, date | None], copies: list[tuple[datetime, Copy | None]]) -> None:
        cache: dict[tuple[int, str], bool] = {}
        for period in periods:
            day = published[period]
            assert day is not None
            found = self._opening(level, period, day, copies, cache)
            if found is None:
                recorder.gap(FILES[level], f"period_missing_from_capture_after_publication:{level}:{period}")
                continue
            opens, evidence, first = found
            if first is None:
                recorder.gap(FILES[level], f"period_not_in_any_copy:{level}:{period}")
                continue
            try:
                rows = level_rows(first.capture.path, level, [period])
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(first.capture.locator, f"level_file_unreadable:{level}:{type(error).__name__}")
                continue
            relabelled = [row for row in rows if RELABEL in row.question]
            if relabelled:
                # The first copy we hold already prints today's "Super Intelligence (SI)" label,
                # not the question as first published: the question is unknown.
                recorder.gap(first.capture.locator,
                             f"question_relabelled_in_first_copy_held:{level}:{period}:{len(relabelled)}_rows")
            for row in rows:
                if RELABEL not in row.question:
                    self._emit(recorder, level, row, period, "updated", opens, evidence,
                               first.capture, day)

    # --- the 2026 AI supplement ------------------------------------------------------------

    def _supplement(self, recorder: RunRecorder, locator: str) -> None:
        try:
            capture = recorder.load(locator)
            listing = self.selection.get("supplement_listing")
            rows = read_listing(recorder.load(listing).path) if listing else []
            first = next(row for row in rows if row.statuscode == "200")
        except (OSError, ValueError, StopIteration, TypeError) as error:
            recorder.gap(locator, f"supplement_first_capture_unknown:{type(error).__name__}")
            return
        evidence = AvailabilityEvidence(
            "exact", "exact_payload_capture",
            f"{self.selection['supplement_listing']}#first_capture={first.timestamp};digest={first.digest}")
        for level in self.levels:
            try:
                rows = supplement_rows(capture.path, level)
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(locator, f"supplement_unreadable:{level}:{type(error).__name__}")
                continue
            for row in rows:
                if RELABEL in row.question:
                    recorder.gap(locator, f"question_relabelled:supplement:{level}")
                    break
                for column, printed in row.estimates.items():
                    part = column.removeprefix("Estimate").removeprefix(" - ")
                    answer = f"{row.answer}: {part}" if part else row.answer
                    single = Row(row.geography, row.question_id, row.question, row.answer_id, answer,
                                 row.scope, {SUPPLEMENT_PERIOD: printed},
                                 {SUPPLEMENT_PERIOD: row.errors[column]} if column in row.errors else {})
                    self._emit(recorder, level, single, SUPPLEMENT_PERIOD, "supplement", first.time,
                               evidence, capture, None)

    # --- one Record ------------------------------------------------------------------------

    @staticmethod
    def _emit(recorder: RunRecorder, level: str, row: Row, period: str, wording: str,
              opens: datetime, evidence: AvailabilityEvidence, capture: CapturedArtifact,
              published: date | None) -> None:
        printed = row.estimates.get(period)
        if printed is None:
            return                      # "." or empty: the period has no value for this row
        try:
            estimate = percent(printed)
            error = row.errors.get(period)
            standard_error = percent(error) if error else None
        except ValueError as problem:
            recorder.raw_only_row(capture.locator, f"value_not_read:{problem}")
            return
        scope = f":scope{row.scope}" if row.scope else ""
        key = (f"{level}:{row.geography}:{question_key(row.question)}{scope}:"
               f"{slug(row.answer)}:{period}")
        recorder.record(Record(
            record_id=f"{SOURCE_ID}:{key}", source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=key, vintage_key="first_print", native_order=None, available_at=opens,
            availability=evidence, payload_kind="ai_answer_share",
            payload={"period": period, "publication_date": published.isoformat() if published else None,
                     "level": level, "geography": row.geography, "question": row.question,
                     "question_id_printed": row.question_id, "answer": row.answer,
                     "answer_id_printed": row.answer_id, "scope": row.scope, "wording": wording,
                     "estimate": estimate, "estimate_printed": printed,
                     "standard_error": standard_error, "standard_error_printed": row.errors.get(period),
                     "unit": "percent of businesses"},
            provenance=capture.as_provenance(), license_tag=LICENSE_TAG))
