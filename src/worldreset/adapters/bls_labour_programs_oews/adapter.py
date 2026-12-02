"""BLS OEWS releases: each annual news release and the national estimates published with it
(see README.md).

``acquire.py`` writes a selection naming each release, its archive page and the national file
of the May estimates it announces::

    {"start_day": "2017-01-01", "end_day": "2026-08-31", "listing": "listing/ocwage-<day>.htm",
     "groups": ["total", "major"],                       # optional: only these occupation groups
     "releases": [{"release_day": "2025-04-02", "archive": "archives/ocwage_04022025.htm",
                   "copy": null, "year": 2024, "data": "data/oesm24nat.zip"}]}

The release text is a ``release`` Record, first print or reissue as ``_bls_news_release``
decides. Each estimate of the national cross-industry file (``national_M<year>_dl.xlsx`` inside
``oesm<yy>nat.zip``) is a ``release_table`` Record: one occupation and one measure (employment,
a mean or percentile wage, a standard error). It opens at the release time when every file in
the zip was written no later than the release day (the zip's own entry dates); a file written
later opens at the end of the day it was written.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters._bls_news_release.release import (
    ZONE,
    Page,
    Print,
    archive_url,
    decode,
    listed_releases,
    prints,
)
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "bls-labour-programs-oews"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "bls-labour-programs-oews-v1"      # raise it whenever a parsing or time rule changes
LICENSE_TAG = "us-bls:us-government-public-domain:cite-bls-as-source"
STEM = "ocwage"
BASE_URL = "https://www.bls.gov"
# The measures read, with the file's own descriptions (its "Field Descriptions" sheet) and units.
MEASURES = {
    "TOT_EMP": ("Employment, rounded to the nearest 10 (excludes self-employed)", "workers"),
    "EMP_PRSE": ("Percent relative standard error (PRSE) for the employment estimate", "percent"),
    "H_MEAN": ("Mean hourly wage", "US dollars per hour"),
    "A_MEAN": ("Mean annual wage", "US dollars per year"),
    "MEAN_PRSE": ("Percent relative standard error (PRSE) for the mean wage estimate", "percent"),
    "H_PCT10": ("Hourly 10th percentile wage", "US dollars per hour"),
    "H_PCT25": ("Hourly 25th percentile wage", "US dollars per hour"),
    "H_MEDIAN": ("Hourly median wage (or the 50th percentile)", "US dollars per hour"),
    "H_PCT75": ("Hourly 75th percentile wage", "US dollars per hour"),
    "H_PCT90": ("Hourly 90th percentile wage", "US dollars per hour"),
    "A_PCT10": ("Annual 10th percentile wage", "US dollars per year"),
    "A_PCT25": ("Annual 25th percentile wage", "US dollars per year"),
    "A_MEDIAN": ("Annual median wage (or the 50th percentile)", "US dollars per year"),
    "A_PCT75": ("Annual 75th percentile wage", "US dollars per year"),
    "A_PCT90": ("Annual 90th percentile wage", "US dollars per year"),
}
# Marks the file prints instead of a number (its Field Descriptions sheet).
MARKS = {"*": "wage estimate not available", "**": "employment estimate not available",
         "#": "wage at or above the top of the range the file states (e.g. $115.00 per hour or "
              "$239,200 per year for May 2024)",
         "~": "percent of establishments reporting the occupation is less than 0.5%"}
_TITLE = re.compile(r"OCCUPATIONAL EMPLOYMENT AND WAGES\s*\S+\s*MAY (\d{4})")
_SOC = re.compile(r"^\d{2}-\d{4}$")


def content(markup: str) -> object:
    return Page.read(markup).text


def estimate_year(text: str) -> int:
    """The May estimates a release announces, from its heading ("... -- MAY 2024")."""
    found = _TITLE.search(text)
    if found is None:
        raise ValueError("release heading names no May estimates")
    return int(found.group(1))


def national_rows(body: bytes, year: int) -> tuple[list[dict[str, Any]], datetime]:
    """The rows of the zip's national file, as dicts by header, and the latest time a file in
    the zip was written (the zip's entry times, local to BLS, no zone)."""
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        names = [info for info in archive.infolist() if not info.is_dir()]
        wanted = [info for info in names
                  if Path(info.filename).name.lower() == f"national_m{year}_dl.xlsx"]
        if len(wanted) != 1:
            raise ValueError(f"no national_M{year}_dl.xlsx in the zip")
        written = max(datetime(*info.date_time) for info in names)    # noqa: DTZ001 (no zone given)
        book = openpyxl.load_workbook(io.BytesIO(archive.read(wanted[0])), read_only=True)
    sheet = book[book.sheetnames[0]]
    rows = sheet.iter_rows(values_only=True)
    header = [str(cell).strip().upper() if cell is not None else "" for cell in next(rows)]
    missing = {"OCC_CODE", "OCC_TITLE", *MEASURES} - set(header)
    if missing or not ({"O_GROUP", "OCC_GROUP"} & set(header)):
        raise ValueError(f"national file lacks columns {sorted(missing)}")
    out = []
    for values in rows:
        if values is None or all(cell is None for cell in values):
            continue
        if len(values) != len(header):
            raise ValueError("a row of the national file has another number of cells")
        out.append(dict(zip(header, values, strict=True)))
    book.close()
    return out, written


def number(cell: Any) -> float | None:
    """A cell's value, or None for a mark ("*", "#") or an empty cell."""
    if isinstance(cell, bool) or cell is None:
        return None
    if isinstance(cell, (int, float)):
        return float(cell)
    text = str(cell).strip().replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


class BlsLabourProgramsOewsAdapter:
    """One ``release`` per print and one ``release_table`` Record per occupation and measure."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.end = date.fromisoformat(self.selection["end_day"])
        self.only = set(self.selection.get("days", []))
        self.groups = set(self.selection.get("groups", []))

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        releases = sorted(self.selection["releases"], key=lambda item: item["release_day"])
        if not self.only and releases:
            recorder.window({item["release_day"]: end_of_day(date.fromisoformat(
                item["release_day"]), ZONE) for item in releases})
        try:
            listed = set(listed_releases(decode(recorder.load(self.selection["listing"]).path
                                                .read_bytes()), STEM))
        except (OSError, ValueError) as error:
            recorder.gap(self.selection["listing"], f"listing_unavailable:{type(error).__name__}")
            return recorder.finish()
        for release in releases:
            period = None if self.only else release["release_day"]
            if date.fromisoformat(release["release_day"]) not in listed:
                recorder.gap(release["archive"], "release_not_in_listing", period=period)
                continue
            self._release(recorder, release, period)
        return recorder.finish()

    def _release(self, recorder: RunRecorder, release: dict[str, Any], period: str | None) -> None:
        day = date.fromisoformat(release["release_day"])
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
            year = estimate_year(Page.read(markup).text)
        except ValueError as error:
            recorder.gap(release["archive"], f"release_not_recognised:{error}", period=period)
            return
        if year != release["year"]:
            recorder.gap(release["archive"], f"release_announces_may_{year}_not_{release['year']}",
                         period=period)
            return
        if gap:
            recorder.gap(release.get("copy") or release["archive"], f"first_print:{gap}",
                         period=period)
        for index, made in enumerate(found):
            self._document(recorder, day, index, made, year)
        try:
            self._estimates(recorder, release, day, year, Page.read(markup).release_time)
        except (OSError, ValueError, zipfile.BadZipFile, KeyError) as error:
            recorder.gap(release["data"], f"national_file_unreadable:{type(error).__name__}:{error}",
                         period=period)

    def _document(self, recorder: RunRecorder, day: date, index: int, made: Print, year: int) -> None:
        page = Page.read(made.markup)
        version = "first_print" if made.kind == "first_print" else f"reissue_{made.day.isoformat()}"
        evidence = AvailabilityEvidence(
            made.precision, made.basis, f"{made.capture.url}#{made.rule};sha256={made.capture.sha256}",
            source_local_zone=ZONE if made.precision != "exact" else None)
        recorder.record(Record(
            record_id=f"{SOURCE_ID}:{day.isoformat()}:{version}", logical_key=day.isoformat(),
            vintage_key=version, payload_kind="release", source_id=SOURCE_ID, archetype=ARCHETYPE,
            native_order=int(f"{day:%Y%m%d}{index}"), available_at=made.opens,
            availability=evidence, provenance=made.capture.as_provenance(),
            license_tag=LICENSE_TAG,
            payload={"release_day": day.isoformat(), "print": version, "estimate_year": year,
                     "title": f"Occupational Employment and Wages, May {year}",
                     "reissue_note": page.reissue_note, "url": archive_url(STEM, day),
                     "text": page.text}))

    def _estimates(self, recorder: RunRecorder, release: dict[str, Any], day: date, year: int,
                   release_time: datetime) -> None:
        capture = recorder.load(release["data"])
        rows, written = national_rows(capture.path.read_bytes(), year)
        if written.date() <= day:
            opens, precision = release_time, "exact"
            rule = (f"rule=zip-entries-written-by-{written:%Y-%m-%dT%H:%M}-before-release-"
                    f"embargo-{ZONE}")
            basis = "source_declared_time"
        else:
            # Written after the release: the file was rebuilt, and opens with the day it was.
            opens, precision = end_of_day(written.date(), ZONE), "day"
            rule = f"rule=zip-entries-written-{written:%Y-%m-%dT%H:%M}-end-of-day-{ZONE}"
            basis = "direct_public_time"
        evidence = AvailabilityEvidence(precision, basis,
                                        f"{capture.url}#{rule};sha256={capture.sha256}",
                                        source_local_zone=ZONE if precision == "day" else None)
        records = []
        for row in rows:
            code = str(row["OCC_CODE"]).strip()
            group = str(row.get("O_GROUP") or row.get("OCC_GROUP") or "").strip().lower()
            if not _SOC.match(code):
                raise ValueError(f"occupation code {code!r} is not a SOC code")
            # The national file of 2020 on carries area, industry and ownership columns: every
            # row must be the cross-industry U.S. total (AREA 99, NAICS 000000).
            if str(row.get("AREA", "99")) != "99" or str(row.get("NAICS", "000000")) != "000000":
                raise ValueError(f"row {code} is not the U.S. cross-industry estimate")
            if self.groups and group not in self.groups:
                continue
            for measure, (label, unit) in MEASURES.items():
                cell = row[measure]
                printed = "" if cell is None else str(cell).strip()
                key = f"{year}:{code}:{measure}"
                records.append(Record(
                    record_id=f"{SOURCE_ID}:{key}", logical_key=key, vintage_key=f"may-{year}",
                    payload_kind="release_table", source_id=SOURCE_ID, archetype=ARCHETYPE,
                    native_order=None, available_at=opens, availability=evidence,
                    provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
                    payload={"release_day": day.isoformat(), "estimate_year": year,
                             "occupation_code": code,
                             "occupation_title": str(row["OCC_TITLE"]).strip(),
                             "occupation_group": group, "measure": measure.lower(),
                             "measure_label": label, "value": number(cell), "printed": printed,
                             "mark": MARKS.get(printed), "unit": unit,
                             "annual_only": str(row.get("ANNUAL") or "").strip().upper() == "TRUE",
                             "hourly_only": str(row.get("HOURLY") or "").strip().upper() == "TRUE",
                             "url": capture.url}))
        for record in records:
            recorder.record(record)
