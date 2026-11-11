"""Turn the Wayback copies of one CBO workbook into versioned Records (both Sources).

A selection names each file (its ``vintage``, the original URL, the report the Contents sheet
must name and its day) and the copies saved for it, first capture first:

    {"files": [{"vintage": "2019-08", "url": "https://www.cbo.gov/.../51118-2019-08-budgetprojections.xlsx",
                "report": {"title": "An Update to the Budget and Economic Outlook: 2019 to 2029",
                           "day": "2019-08-21"},
                "copies": ["wayback/20190903135617/51118-2019-08.xlsx",
                           "wayback/20190930185047/51118-2019-08.xlsx"]}]}

Rules (the Source cards cite the evidence):

- The first complete copy is the file as published. Its values open at the end of the report day
  (New York); the report is the one the Contents sheet names, which is not always the file month.
  A Contents sheet that names a different report than the selection is a Gap for the file.
- A repost note already in the first copy, dated after the report: a note naming tables opens those
  tables at the end of the note's day, the rest at the report day; the values from before that
  correction are a Gap. A note naming no table moves the whole file to its day.
- Later copies are compared by value, never by bytes. A changed value is a new version at the end
  of the day of the note (in that copy) that explains it; without such a note it is a Gap, never
  served. A line that appears later is a new Record, at its note's day, else at the copy's own
  time (the earliest proof it was public). A line whose label alone changed is not new.
- A copy that does not parse to its end (cut at 1 MiB or 5 MiB) is skipped, with a Gap.
- ``posted`` (the day a value opened) is the version field; ``vintage`` is a plain filter, since a
  new projections file is a new forecast, not a new value of the old one.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from worldreset.adapters._cbo import LICENSE_TAG, ZONE
from worldreset.adapters._cbo.notes import Note, applies, read_notes
from worldreset.adapters._cbo.wayback import body, complete, headers_file, orig_last_modified
from worldreset.adapters._cbo.workbook import Row, TemplateError, contents_text, open_book, texts
from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

_STAMP = re.compile(r"(?:^|/)wayback/(\d{14})/")
Parser = Callable[[Any], tuple[dict[str, list[Row]], dict[str, str]]]


def copy_time(filename: str) -> datetime:
    match = _STAMP.search(filename)
    if match is None:
        raise ValueError(f"not a wayback/<timestamp>/ copy: {filename}")
    return datetime.strptime(match[1], "%Y%m%d%H%M%S").replace(tzinfo=UTC)


def _normal(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower().replace("’", "'")).strip()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def names_report(contents: str, title: str) -> bool:
    """True when the Contents text names ``title`` itself, not a longer title holding it ("An
    Update to the Budget and Economic Outlook" holds "The Budget and Economic Outlook")."""
    text, wanted = f" {_normal(contents)} ", _normal(title)
    return any(not text[:match.start()].endswith(" update to ")
               for match in re.finditer(r"(?<= )" + re.escape(wanted) + r"(?= )", text))


class FileVersions:
    """One file's Records across its copies, for one Source."""

    def __init__(self, recorder: RunRecorder, source_id: str, archetype: str, parser: Parser,
                 payload: Callable[[Row, dict[str, Any]], dict[str, Any]]) -> None:
        self.recorder, self.source_id, self.archetype = recorder, source_id, archetype
        self.parser, self.payload = parser, payload
        self.last_modified: dict[str, str | None] = {}

    def _last_modified(self, filename: str) -> str | None:
        """The provider's Last-Modified from the copy's saved headers: provenance, never the gate."""
        try:
            saved = self.recorder.load(headers_file(filename))
        except (FileNotFoundError, ValueError, KeyError):
            return None
        return orig_last_modified(json.loads(saved.path.read_text()))

    def run(self, entry: dict[str, Any]) -> None:
        vintage = entry["vintage"]
        report_day = date.fromisoformat(entry["report"]["day"])
        loaded: list[tuple[CapturedArtifact, dict[str, list[Row]], list[Note]]] = []
        for filename in sorted(entry["copies"], key=copy_time):
            try:
                capture = self.recorder.load(filename)
            except (FileNotFoundError, ValueError, KeyError):
                self.recorder.gap(filename, f"missing_copy:{vintage}")
                continue
            self.last_modified[capture.locator] = self._last_modified(filename)
            data = capture.path.read_bytes()
            if not complete(data, "xlsx"):
                self.recorder.gap(filename, f"truncated_copy:{vintage}")
                continue
            book = open_book(body(data))
            try:
                if not loaded and not names_report(contents_text(book), entry["report"]["title"]):
                    self.recorder.gap(filename, f"contents_names_other_report:{vintage}")
                    return
                tables, failed = self.parser(book)
                notes = read_notes(texts(book), report_day)
            except TemplateError as error:
                self.recorder.gap(filename, f"template_mismatch:{vintage}:{error}")
                continue
            finally:
                book.close()
            for table, reason in failed.items():
                self.recorder.gap(filename, f"template_mismatch:{vintage}:{table}:{reason}")
            loaded.append((capture, tables, notes))
        if not loaded:
            self.recorder.gap(entry["url"], f"no_complete_copy:{vintage}")
            return
        self._first(entry, report_day, *loaded[0])
        for capture, tables, notes in loaded[1:]:
            self._later(entry, capture, tables, notes)

    # The current version of every key: (row, posted day).
    def _first(self, entry: dict[str, Any], report_day: date, capture: CapturedArtifact,
               tables: dict[str, list[Row]], notes: list[Note]) -> None:
        whole = [note for note in notes if note.tables is None]
        base = max([report_day, *(note.day for note in whole)])
        self.current: dict[tuple[str, ...], tuple[Row, date]] = {}
        for table, rows in tables.items():
            named = [note for note in notes if note.tables and table in note.tables]
            opens = max([base, *(note.day for note in named)])
            if opens > base:
                self.recorder.gap(capture.locator, f"values_before_correction_not_archived:{entry['vintage']}:{table}",
                                  time_range=(end_of_day(base, ZONE).isoformat(), end_of_day(opens, ZONE).isoformat()))
            reason = (f"repost_note:{named[-1].text}" if named else
                      f"repost_note:{whole[-1].text}" if whole else f"report_day:{entry['report']['title']}")
            for row in rows:
                self._emit(entry, capture, row, opens, reason)

    def _later(self, entry: dict[str, Any], capture: CapturedArtifact, tables: dict[str, list[Row]],
               notes: list[Note]) -> None:
        seen = {row.key(): row for rows in tables.values() for row in rows}
        gone = {key: row for key, (row, _) in self.current.items() if key not in seen}
        relabeled = {(r.table, r.section, r.unit, r.period, r.position, r.value) for r in gone.values()}
        at = copy_time(capture.locator)
        for key, row in seen.items():
            known = self.current.get(key)
            if known is not None and known[0].value == row.value:
                continue
            if known is None and (row.table, row.section, row.unit, row.period, row.position, row.value) in relabeled:
                continue                        # the label alone changed
            since = known[1] if known else None
            explaining = [n for n in notes if applies(n, row.table) and (since is None or n.day > since) and n.day <= at.date()]
            if explaining:
                note = explaining[-1]
                self._emit(entry, capture, row, note.day, f"repost_note:{note.text}")
            elif known is None:
                self._emit(entry, capture, row, None, "first_copy_holding_line")
            else:
                self.recorder.gap(capture.locator, f"changed_value_without_note:{entry['vintage']}:{'|'.join(key)}")

    def _emit(self, entry: dict[str, Any], capture: CapturedArtifact, row: Row, posted: date | None,
              reason: str) -> None:
        if posted is None:              # a line added later with no note: the copy's own time
            available = copy_time(capture.locator)
            evidence = AvailabilityEvidence("exact", "exact_payload_capture", f"{capture.url}#{reason}")
            posted_day = available.date()
        else:
            available = end_of_day(posted, ZONE)
            evidence = AvailabilityEvidence("day", "source_declared_time",
                                            f"{capture.url}#posted={posted}&{reason}"[:900], ZONE)
            posted_day = posted
        key = "|".join((entry["vintage"], *row.key()))
        self.current[row.key()] = (row, posted_day)
        payload = self.payload(row, entry) | {"posted": posted_day.isoformat(), "vintage": entry["vintage"],
                                              "report": entry["report"]["title"],
                                              "report_day": entry["report"]["day"]}
        self.recorder.record(Record(
            record_id=f"{self.source_id}:{_slug(key)[:80]}-{hashlib.sha1(key.encode()).hexdigest()[:10]}:{posted_day.isoformat()}",
            source_id=self.source_id, archetype=self.archetype,
            logical_key=key, vintage_key=posted_day.isoformat(), native_order=None,
            available_at=available, availability=evidence,
            payload_kind="value", payload=payload,
            provenance=capture.as_provenance() | {"source_url": entry["url"],
                                                   "orig_last_modified": self.last_modified.get(capture.locator)},
            license_tag=LICENSE_TAG))
