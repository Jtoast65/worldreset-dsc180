"""BLS JOLTS news releases: each print of a release and every value in its tables (see README.md).

``acquire.py`` writes a selection naming each release and the files read for it::

    {"start_day": "2017-01-01", "end_day": "2026-08-31",
     "listing": "listing/jolts.htm",
     "releases": [{"release_day": "2026-02-05", "archive": "archives/jolts_02052026.htm",
                   "copy": null}]}

``archive`` is today's archive page; ``copy`` a Wayback copy of ``jolts.nr0.htm`` taken on the
release day after 10:00 a.m. Eastern, sought only when the archive page is not the first print
(``_bls_news_release.release`` has the rule). Each print is a ``release`` Record (the text) and
one ``release_table`` Record per table cell: a series (measure, row, level or rate, seasonal
adjustment) in one month or year, as that print printed it. Revised months are versions of the
same series and month in later releases.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from worldreset.adapters._bls_news_release.release import (
    ZONE,
    Page,
    Print,
    archive_url,
    decode,
    listed_releases,
    prints,
)
from worldreset.adapters.bls_labour_programs_jolts.tables import Cell, cells, value
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "bls-labour-programs-jolts"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "bls-labour-programs-jolts-v1"      # raise it whenever a parsing or time rule changes
LICENSE_TAG = "us-bls:us-government-public-domain:cite-bls-as-source"
STEM = "jolts"
# Releases BLS did not publish: the reference month, the release day it had been scheduled for
# (BLS's 2025 lapse page), the later release that says so and the sentence it prints. The record
# opens with that release, the first print to state it.
NOT_PUBLISHED = {
    "2025-09": (date(2025, 11, 4), date(2025, 12, 9),
                ("Publication of the September 2025 JOLTS news release was canceled due to a "
                 "lapse in appropriations.")),
}
_TITLE = re.compile(r"JOB OPENINGS AND LABOR TURNOVER\s*\S+\s*([A-Z]+ \d{4})")
_MEASURE = re.compile(r"^(.*?) (?:levels and rates|levels|rates) by ")


def content(markup: str) -> object:
    """What a print says: its text and every cell, so page furniture alone is no new print."""
    return (Page.read(markup).text, tuple(cells(markup)))


def series_of(cell: Cell) -> dict[str, Any]:
    """The series a cell belongs to, its title as printed and its unit."""
    found = _MEASURE.match(cell.caption)
    if found is None:
        raise ValueError(f"table caption not recognised: {cell.caption}")
    measure = found.group(1)
    adjustment = ("not seasonally adjusted" if "not seasonally adjusted" in cell.caption
                  else "seasonally adjusted")
    group = (cell.group or cell.caption).lower()
    kind = "level" if "level" in group else "rate"
    *section, row = cell.path
    if section and "separations levels and rates by establishment size" in cell.caption:
        # A size-class table: its section headings are the measures ("JOB OPENINGS", "QUITS").
        measure = section[0].capitalize()
        row = "Total private, all size classes" if row == "Total private" else f"establishment size {row}"
    title = f"JOLTS {measure.lower()} {kind}, {row}, {adjustment}"
    return {"series": "|".join([measure, *section, row, kind, adjustment]).lower(),
            "series_title": title, "measure": measure, "row": row, "kind": kind,
            "seasonal_adjustment": adjustment,
            "unit": "thousands" if kind == "level" else "percent"}


class BlsLabourProgramsJoltsAdapter:
    """One ``release`` and its ``release_table`` rows per print, and a ``not_published`` Record
    for a cancelled release."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start = date.fromisoformat(self.selection["start_day"])
        self.end = date.fromisoformat(self.selection["end_day"])
        self.only = set(self.selection.get("days", []))

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        releases = sorted(self.selection["releases"], key=lambda item: item["release_day"])
        if not self.only and releases:
            # The window is the selection's release days: a Gap holds the frontier at its day.
            recorder.window({item["release_day"]: end_of_day(date.fromisoformat(
                item["release_day"]), ZONE) for item in releases})
        # The listing names every release BLS published; a selected day it does not name is not
        # a release of this program (a typing error, or a page of another program).
        listed = None
        if "listing" in self.selection:
            try:
                listed = set(listed_releases(decode(recorder.load(self.selection["listing"]).path
                                                    .read_bytes()), STEM))
            except (OSError, ValueError) as error:
                recorder.gap(self.selection["listing"], f"listing_unavailable:{type(error).__name__}")
                return recorder.finish()
        for release in releases:
            if listed is not None and date.fromisoformat(release["release_day"]) not in listed:
                recorder.gap(release["archive"], "release_not_in_listing",
                             period=None if self.only else release["release_day"])
                continue
            self._release(recorder, release)
        return recorder.finish()

    def _release(self, recorder: RunRecorder, release: dict[str, Any]) -> None:
        day = date.fromisoformat(release["release_day"])
        period = None if self.only else release["release_day"]
        try:
            archive = recorder.load(release["archive"])
            markup = decode(archive.path.read_bytes())
        except (OSError, ValueError) as error:
            recorder.gap(release["archive"], f"archive_page_unavailable:{type(error).__name__}",
                         period=period)
            return
        copy = None
        if release.get("copy"):
            try:
                copied = recorder.load(release["copy"])
                copy = (decode(read_copy(recorder.load, release["copy"])), copied,
                        copy_time(copied.url))
            except (OSError, ValueError) as error:
                recorder.gap(release["copy"], f"release_day_copy_unreadable:{type(error).__name__}",
                             period=period)
        try:
            found, gap = prints(day, (markup, archive), copy, content)
        except ValueError as error:
            recorder.gap(release["archive"], f"release_not_recognised:{error}", period=period)
            return
        if gap:
            recorder.gap(release.get("copy") or release["archive"], f"first_print:{gap}",
                         period=period)
        for index, made in enumerate(found):
            try:
                self._print(recorder, day, index, made)
            except ValueError as error:
                recorder.gap(made.capture.locator, f"print_not_recognised:{error}", period=period)

    def _print(self, recorder: RunRecorder, day: date, index: int, made: Print) -> None:
        page = Page.read(made.markup)
        found = cells(made.markup)
        heading = _TITLE.search(page.text)
        reference = heading.group(1).title() if heading else None
        version = "first_print" if made.kind == "first_print" else f"reissue_{made.day.isoformat()}"
        url = archive_url(STEM, day)
        evidence = AvailabilityEvidence(
            made.precision, made.basis, f"{made.capture.url}#{made.rule};sha256={made.capture.sha256}",
            source_local_zone=ZONE if made.precision != "exact" else None)
        common = {"source_id": SOURCE_ID, "archetype": ARCHETYPE,
                  "native_order": int(f"{day:%Y%m%d}{index}"), "available_at": made.opens,
                  "availability": evidence, "provenance": made.capture.as_provenance(),
                  "license_tag": LICENSE_TAG}
        vintage = f"{day.isoformat()}:{version}"
        # Every Record of the print is built before any is recorded: a print that does not read
        # whole is one Gap, never part of a table.
        records = [Record(
            record_id=f"{SOURCE_ID}:{day.isoformat()}:{version}", logical_key=day.isoformat(),
            vintage_key=version, payload_kind="release",
            payload={"release_day": day.isoformat(), "print": version,
                     "title": f"Job Openings and Labor Turnover, {reference or day.isoformat()}",
                     "reference_month": reference, "reissue_note": page.reissue_note,
                     "url": url, "text": page.text}, **common)]
        for cell in found:
            series = series_of(cell)
            key = f"{series['series']}:{cell.period}"
            records.append(Record(
                record_id=f"{SOURCE_ID}:{key}:{vintage}", logical_key=key, vintage_key=vintage,
                payload_kind="release_table",
                payload={"release_day": day.isoformat(), "print": version, **series,
                         "period": cell.period, "preliminary": cell.preliminary,
                         "table": cell.table, "value": value(cell.printed),
                         "printed": cell.printed, "url": url}, **common))
        if len({record.record_id for record in records}) != len(records):
            raise ValueError("two cells of the print name one series and period")
        for month, (scheduled, announced, sentence) in NOT_PUBLISHED.items():
            if announced != day or made.kind != "first_print":
                continue
            if sentence not in re.sub(r"\s+", " ", page.text.replace("|", " ")):
                raise ValueError(f"the release of {day} does not say the {month} release was "
                                 "not published")
            records.append(Record(
                record_id=f"{SOURCE_ID}:not_published:{month}", logical_key=f"not_published:{month}",
                vintage_key="announced", payload_kind="not_published",
                payload={"release_day": scheduled.isoformat(), "print": "first_print",
                         "title": f"Job Openings and Labor Turnover, {month}: not published",
                         "reference_month": month, "reissue_note": None, "url": url,
                         "text": sentence}, **{**common, "native_order": int(f"{day:%Y%m%d}9")}))
        for record in records:
            recorder.record(record)
