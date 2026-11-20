"""Turn the Wayback copies of one CBO workbook into versioned Records (both Sources).

A selection entry names a file's vintage, its URLs, the listings of their folders, the copies
captured and the picks the Archive would not serve whole (``acquire.py``). Rules (the Source cards
cite the evidence):

- **The copies are the listings' picks.** The listings must cover the report day and every copy
  read; every pick must be a saved copy (matched by its CDX digest) or a recorded unread one.
- **The report** is the publication the first copy's first sheet names (``cbo.gov/publication/<id>``,
  a cell of its own); its day is the date the Archive's copy of that page prints. No page, no
  Records for the file.
- **The first copy** opens at the end of the report day in New York, however late the Archive
  took it, unless it shows a later version (``first_opening``): bytes written after the report
  day and every note's day (the workbook's own save time, else the origin's Last-Modified) open
  at the later of those times; otherwise a note on its first sheet dated after the report day
  opens the tables it names at the end of the note's day (the whole file when it names none).
  What nothing can show (a print changed and changed back before the Archive came) is not
  guarded against. The values a later opening hides from the report day on are a Gap.
- **Later copies** are compared by value, never by bytes. A changed value is a new version at the
  end of the day of a note (in that copy, dated from the previous copy's capture day on) that
  covers its table, never before the copy's Last-Modified; without such a note it is a Gap, never
  served. A line that appears later is a new Record at such a note's day, else at the copy's
  capture; a line of a table the copy prints that is no longer there (renamed or dropped) gets a
  tombstone at the same opening, so a search stops showing it.
- A sheet that fits no layout is a Gap (``workbook.py``): ``layout_not_read`` for layouts left out
  on purpose, ``template_mismatch`` for the rest, ``sheet_not_read`` for a sheet that is no table.
- ``posted`` (the day a value opened, New York) is the version field; ``vintage`` is in the key,
  since a new projections file is a new forecast, not a new value of the old one.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

from worldreset.adapters._cbo import LICENSE_TAG, ZONE
from worldreset.adapters._cbo.copies import listing_range, picks
from worldreset.adapters._cbo.notes import Note, read_notes, tables_of
from worldreset.adapters._cbo.report_page import report_day
from worldreset.adapters._cbo.workbook import (
    LayoutNotRead,
    Row,
    TemplateError,
    first_sheet_texts,
    open_book,
    publication_id,
    read_sheet,
    saved_at,
    table_key,
    visible_sheets,
)
from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Snapshot, tombstone
from worldreset.adapters.wayback import (
    CdxRow,
    copy_time,
    origin_last_modified,
    read_copy,
    read_listing,
)
from worldreset.core.models import AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

Payload = Callable[[Row], dict[str, Any]]


@dataclass(frozen=True)
class _Copy:
    capture: CapturedArtifact
    at: datetime                       # the capture the Archive served
    last_modified: datetime | None     # the origin's, as the Archive kept it
    tables: dict[str, list[Row]]
    saved: datetime | None             # the workbook's own save time (saved_at)
    texts: list[str]                   # the first sheet's, where the notes and the report are


@dataclass(frozen=True)
class _Opening:
    at: datetime
    evidence: AvailabilityEvidence


class FileVersions:
    """One file's Records across its copies, for one Source."""

    def __init__(self, recorder: RunRecorder, source_id: str, archetype: str, family: str,
                 payload: Payload) -> None:
        self.recorder, self.source_id, self.archetype = recorder, source_id, archetype
        self.family, self.payload = family, payload
        self.load = recorder.load
        # The current version of each key: (row, the opening it was emitted at).
        self.current: dict[tuple[str, ...], tuple[Row, _Opening]] = {}

    def run(self, entry: dict[str, Any], reports: dict[str, dict[str, str | None]]) -> None:
        vintage = entry["vintage"]
        # Every listing and copy is evidence for the others (which copy is first, what changed
        # between two): with one missing, nothing of the file is served.
        if not self._present([*entry["listings"], *entry["copies"],
                              *(f"{name}.headers.json" for name in entry["copies"])], vintage):
            return
        rows = [row for name in entry["listings"] for row in read_listing(self.load(name).path)]
        listed = picks(rows, self.family, vintage)
        if not listed:
            self.recorder.gap(None, f"no_listed_capture:{vintage}")
            return
        saved = {_cdx_digest(self.load(name).path.read_bytes()): name for name in entry["copies"]}
        unread = {copy["copy"]: copy["problem"] for copy in entry["unread"]}
        readable: list[tuple[CdxRow, str]] = []
        for row in listed:
            if row.digest in saved:
                readable.append((row, saved.pop(row.digest)))
                continue
            url = f"https://web.archive.org/web/{row.timestamp}id_/{row.original}"
            self.recorder.gap(url, f"copy_unread:{vintage}:{unread.get(url, 'not_captured')}")
        if saved:
            raise ValueError(f"{vintage}: copies {sorted(saved.values())} are no picks of the file's listings")
        if not readable:
            self.recorder.gap(None, f"no_whole_copy:{vintage}")
            return
        first_name = readable[0][1]
        copies = [copy for _, name in readable if (copy := self._read(name, vintage)) is not None]
        if not copies or copies[0].capture.locator != first_name:
            self.recorder.gap(first_name, f"first_copy_unreadable:{vintage}")
            return
        try:
            number = publication_id(copies[0].texts)
        except TemplateError as error:
            self.recorder.gap(first_name, f"report_unnamed:{vintage}:{error}")
            return
        report = reports.get(str(number))
        if report is None or report["page"] is None:
            self.recorder.gap(first_name, f"report_page_missing:{vintage}:{number}")
            return
        if not self._present([report["listing"], report["page"], f"{report['page']}.headers.json"], vintage):
            return
        self.load(report["listing"])
        page = self.load(report["page"])
        day = report_day(read_copy(self.load, report["page"]))
        if day is None:
            self.recorder.gap(page.locator, f"report_day_unread:{vintage}:{number}")
            return
        # The listings are the evidence that no earlier copy exists and which copies came later:
        # they must reach back to the report day and forward to the last copy read.
        covered = [listing_range(self.load(name).url) for name in entry["listings"]]
        if any(start.date() > day or end < copies[-1].at for start, end in covered):
            self.recorder.gap(None, f"listing_does_not_cover:{vintage}")
            return
        self._first(entry, number, day, page, copies[0])
        for previous, copy in pairwise(copies):
            self._later(entry, number, day, previous, copy)

    def _present(self, names: list[str], vintage: str) -> bool:
        """Whether every Raw capture named is there and unchanged; a Gap for each one that is not."""
        missing = []
        for name in names:
            try:
                self.load(name)
            except (FileNotFoundError, ValueError):     # absent, or its bytes changed (load_capture)
                missing.append(name)
        for name in missing:
            self.recorder.gap(name, f"missing_capture:{vintage}")
        return not missing

    def _read(self, name: str, vintage: str) -> _Copy | None:
        capture = self.load(name)
        self.load(f"{name}.headers.json")
        data = read_copy(self.load, name)
        book = open_book(data)
        try:
            texts = first_sheet_texts(book)
            visible = visible_sheets(book)
            for sheet in book.worksheets:
                if sheet not in visible:
                    self.recorder.gap(name, f"sheet_not_read:{vintage}:{sheet.title.strip()}:hidden")
            keys = [(sheet, table_key(sheet.title)) for sheet in visible[1:]]
            counts = Counter(key for _, key in keys)
            tables: dict[str, list[Row]] = {}
            for sheet, key in keys:
                if key is None:
                    self.recorder.gap(name, f"sheet_not_read:{vintage}:{sheet.title.strip()}:no table")
                elif counts[key] > 1:      # which one CBO meant is not shown: neither is served
                    self.recorder.gap(name, f"template_mismatch:{vintage}:{key}:two sheets hold the table")
                else:
                    try:
                        tables[key] = read_sheet(sheet, key)
                    except LayoutNotRead as error:
                        self.recorder.gap(name, f"layout_not_read:{vintage}:{key}:{error}")
                    except TemplateError as error:
                        self.recorder.gap(name, f"template_mismatch:{vintage}:{key}:{error}")
        finally:
            book.close()
        if not tables:
            self.recorder.gap(name, f"no_table_read:{vintage}")
            return None
        return _Copy(capture, copy_time(capture.url), origin_last_modified(self.load, name), tables,
                     saved_at(data), texts)

    # --- the first copy -------------------------------------------------------------------

    def _first(self, entry: dict[str, Any], number: int, day: date, page: CapturedArtifact,
               copy: _Copy) -> None:
        vintage = entry["vintage"]
        report_end = end_of_day(day, ZONE)
        notes = read_notes(copy.texts, day)
        tables = set(copy.tables)
        for table, rows in copy.tables.items():
            opening = first_opening(day, notes, table, tables, last_modified=copy.last_modified,
                                    saved=copy.saved, copy_url=copy.capture.url, page_url=page.url)
            if opening.at > report_end:
                self.recorder.gap(copy.capture.locator,
                                  f"values_before_correction_not_archived:{vintage}:{table}",
                                  time_range=(report_end.isoformat(), opening.at.isoformat()))
            for row in rows:
                self._emit(entry, number, day, copy, row, opening)

    # --- later copies ---------------------------------------------------------------------

    def _later(self, entry: dict[str, Any], number: int, day: date, previous: _Copy, copy: _Copy) -> None:
        vintage = entry["vintage"]
        # A note explains a change between two copies only if it is dated between their captures.
        notes = [note for note in read_notes(copy.texts, day)
                 if _local_day(previous.at) <= note.day <= _local_day(copy.at)]
        tables = set(copy.tables)

        def noted(table: str) -> _Opening | None:
            """When a change to ``table`` in this copy opens: at the latest note covering it, never
            before the copy's Last-Modified; None when no note covers it."""
            covering = [note for note in notes if (named := tables_of(note, tables)) is None or table in named]
            if not covering:
                return None
            return _not_before_upload(copy, _at_note(copy.capture.url, max(covering, key=lambda note: note.day)))

        seen = {row.key(): row for rows in copy.tables.values() for row in rows}
        for key, row in seen.items():
            known = self.current.get(key)
            if known is not None and known[0].value == row.value:
                continue
            opening = noted(row.table)
            if opening is None and known is not None:
                self.recorder.gap(copy.capture.locator, f"changed_value_without_note:{vintage}:{'|'.join(key)}")
                continue
            self._emit(entry, number, day, copy, row, opening or _captured(copy, "line first seen in this copy"))
        # A line of a table this copy prints that the copy no longer has (renamed, as in
        # 51118-2023-05's repost correcting two fund names, or dropped) is retracted when the
        # change opens; a table the copy could not read retracts nothing.
        for key in sorted(key for key, (row, _) in self.current.items() if key not in seen and row.table in tables):
            self._retract(entry, copy, key, noted(key[0]) or _captured(copy, "line gone from this copy"))

    # --- Records --------------------------------------------------------------------------

    def _retract(self, entry: dict[str, Any], copy: _Copy, key: tuple[str, ...], opening: _Opening) -> None:
        """A tombstone for ``key`` from ``opening`` on: a search no longer shows the line."""
        del self.current[key]
        posted = _local_day(opening.at).isoformat()
        snapshot = Snapshot(posted, posted, opening.at, opening.evidence,
                            copy.capture.as_provenance() | {"source_url": _original(copy.capture.url)})
        self.recorder.record(tombstone(self.source_id, self.archetype, "|".join((entry["vintage"], *key)),
                                       snapshot, LICENSE_TAG, payload={"posted": posted}))

    def _emit(self, entry: dict[str, Any], number: int, day: date, copy: _Copy, row: Row,
              opening: _Opening) -> None:
        vintage = entry["vintage"]
        posted = _local_day(opening.at)
        key = "|".join((vintage, *row.key()))
        self.current[row.key()] = (row, opening)
        payload = self.payload(row) | {
            "column": row.column, "kind": "actual" if row.actual else "projected",
            "value": row.value, "posted": posted.isoformat(), "vintage": vintage,
            "publication": number, "report_day": day.isoformat()}
        self.recorder.record(Record(
            record_id=f"{self.source_id}:{_slug(key)[:80]}-{hashlib.sha1(key.encode()).hexdigest()[:10]}"
                      f":{posted.isoformat()}",
            source_id=self.source_id, archetype=self.archetype,
            # The day a version opened orders the versions of one value: a later one replaces
            # the earlier in a search from its available_at on.
            logical_key=key, vintage_key=posted.isoformat(), native_order=posted.isoformat(),
            available_at=opening.at, availability=opening.evidence,
            # The kind decides the row's vertical (SPEC: forecasts for a projected value).
            payload_kind="history" if row.actual else "forecast", payload=payload,
            provenance=copy.capture.as_provenance() | {
                "source_url": _original(copy.capture.url),
                "origin_last_modified": copy.last_modified.isoformat() if copy.last_modified else None},
            license_tag=LICENSE_TAG))


def first_opening(day: date, notes: list[Note], table: str, tables: set[str], *,
                  last_modified: datetime | None, saved: datetime | None, copy_url: str,
                  page_url: str) -> _Opening:
    """When ``table`` of a file's first copy opens.

    The copy is taken as the file printed on the report ``day`` however late the Archive took it
    (51135-2025-09: first copy 2026-02-11, written 2025-09-12), unless it shows a later version:

    - the bytes were written after the report day and every note's day: then nothing in them
      opens before they were written. The workbook's own save time (``saved``) decides, since a
      server can re-stamp a file's Last-Modified without changing it (CBO's 2018 site migration
      stamped 51118-2018-04, saved 2018-04-09, with 2018-07-17); the opening is the later of the
      two times (51118-2020-01, saved and served 2020-03-20, after its note of 2020-02-04). A
      workbook without a save time goes by its Last-Modified;
    - otherwise the latest note dated after the report day that covers the table opens it at
      the end of the note's day (51118-2019-05, saved 2019-05-06 and synced 2019-05-11: Table
      3 at its note of 2019-05-08, the rest at the report day). A re-save a note explains
      (51118-2021-02, the day its note restores Table 1-6) leaves the other tables at the report
      day.
    """
    report_end = end_of_day(day, ZONE)
    explained = max([report_end, *(end_of_day(note.day, ZONE) for note in notes)])
    written = saved if saved is not None else last_modified
    if written is not None and written > explained:
        at = max(time for time in (saved, last_modified) if time is not None)
        field = "last-modified" if at == last_modified else "saved"
        return _Opening(at, AvailabilityEvidence("exact", "source_declared_time", f"{copy_url}#{field}={at.isoformat()}"))
    moved = [note for note in notes if (named := tables_of(note, tables)) is None or table in named]
    if moved:
        return _at_note(copy_url, max(moved, key=lambda note: note.day))
    return _Opening(report_end, AvailabilityEvidence("day", "source_declared_time", f"{page_url}#report_day={day}", ZONE))


def _at_note(copy_url: str, note: Note) -> _Opening:
    return _Opening(end_of_day(note.day, ZONE), AvailabilityEvidence(
        "day", "source_declared_time", f"{copy_url}#note={note.text}"[:900], ZONE))


def _captured(copy: _Copy, why: str) -> _Opening:
    return _Opening(copy.at, AvailabilityEvidence(
        "exact", "exact_payload_capture", f"{copy.capture.url}#{why}"))


def _not_before_upload(copy: _Copy, opening: _Opening) -> _Opening:
    """``opening``, or the copy's Last-Modified when that is later: the bytes read were written
    then, so nothing shows they were public earlier."""
    if copy.last_modified is None or copy.last_modified <= opening.at:
        return opening
    return _Opening(copy.last_modified, AvailabilityEvidence(
        "exact", "source_declared_time",
        f"{copy.capture.url}#last-modified={copy.last_modified.isoformat()}"))


def _local_day(at: datetime) -> date:
    return at.astimezone(ZoneInfo(ZONE)).date()


def _cdx_digest(body: bytes) -> str:
    """The CDX digest of a copy's bytes as the Archive stored them (base32 SHA-1)."""
    return base64.b32encode(hashlib.sha1(body).digest()).decode()


def _original(url: str) -> str:
    return re.sub(r"^https://web\.archive\.org/web/\d{14}id_/", "", url)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
