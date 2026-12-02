"""FOMC statements, Implementation Notes, projections and minutes, and the target range each
statement sets (see README.md).

``acquire.py`` saves the Board's press-release listing and every page read, and writes::

    {"start_day": "2017-01-01", "end_day": "2026-08-31",
     "listing": "listing/ne-press-<UTC time>Z.json",
     "pages": {"/newsevents/pressreleases/monetary20220615a.htm":
                   {"file": "pages/newsevents/pressreleases/monetary20220615a.htm", "copy": null}}}

Which items are Records is decided here (``chosen_items``), from the listing:

- "Federal Reserve issues FOMC statement" (79 items, 2017-02-01 to 2026-07-29) and the
  statement of 2019-10-11 after the unscheduled meeting of 2019-10-04 (``EXTRA_STATEMENTS``):
  a ``statement`` and the ``implementation_note`` its page links to (none on 2019-10-11 or
  2020-03-23), and one ``target_range`` row;
- "Federal Reserve Board and Federal Open Market Committee release economic projections ...":
  the ``sep`` page it links to (``fomcprojtablYYYYMMDD.htm``);
- "Minutes of the Federal Open Market Committee, ...": the ``minutes`` page it links to and,
  2017-2020, the full projections addendum that page links to (``fomcminutesYYYYMMDDep.htm``),
  a ``sep`` document too.

Other items (the swap lines of 2020-03-19, the FIMA repo facility of 2020-03-31, discount rate
minutes, schedules) are not read. Every document opens at its listing item's time, New York; the
first-print rule for pages edited later is in ``_prints``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

from worldreset.adapters.fed_fomc.pages import (
    BASE_URL,
    ZONE,
    Item,
    last_update,
    links,
    listing,
    page_text,
    printed_release_time,
    target_range,
)
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "fed-fomc"
ARCHETYPE = "text_documents"
ADAPTER_VERSION = "fed-fomc-v1"      # raise it whenever a parsing or time rule changes
LICENSE_TAG = "us-frb:us-government-public-domain:cite-federal-reserve-board"
STATEMENT_TITLE = "Federal Reserve issues FOMC statement"
SEP_TITLE = "Federal Reserve Board and Federal Open Market Committee release economic projections"
MINUTES_TITLE = "Minutes of the Federal Open Market Committee"
# Statements the listing titles otherwise, and the meeting each follows.
EXTRA_STATEMENTS = {"/newsevents/pressreleases/monetary20191011a.htm": date(2019, 10, 4)}
# Meetings that were not on the year's schedule (the FOMC's meeting calendars).
UNSCHEDULED = {date(2019, 10, 4), date(2020, 3, 3), date(2020, 3, 15), date(2020, 3, 23)}
LINKS = {
    # 2017-02-01 links /newsevents/pressreleases/20170201a1.htm; 2022-03-16 fomcprojtable20220316.htm.
    "statement": r"/newsevents/pressreleases/(?:monetary)?\d{8}a1\.htm",
    "sep": r"/monetarypolicy/fomcprojtabl[e]?\d{8}\.htm",
    "minutes": r"/monetarypolicy/fomcminutes\d{8}\.htm",
    "minutes_page": r"/monetarypolicy/fomcminutes\d{8}ep\.htm",
}
_DAY = re.compile(r"(\d{4})(\d{2})(\d{2})")


def opens_at(item: Item) -> datetime:
    return item.time.replace(tzinfo=ZoneInfo(ZONE)).astimezone(ZoneInfo("UTC"))


def kind_of(item: Item) -> str | None:
    if item.title == STATEMENT_TITLE or item.link in EXTRA_STATEMENTS:
        return "statement"
    if item.title.startswith(SEP_TITLE):
        return "sep"
    if item.title.startswith(MINUTES_TITLE):
        return "minutes"
    return None


def chosen_items(items: Iterable[Item], start: date, end: date,
                 only: set[str]) -> list[tuple[Item, str, datetime]]:
    """The listing's items this Source reads, oldest first, with their kind and opening time."""
    chosen = []
    for item in items:
        kind = kind_of(item)
        day = item.time.date()
        if kind and start <= day <= end and (not only or day.isoformat() in only):
            chosen.append((item, kind, opens_at(item)))
    return sorted(chosen, key=lambda entry: (entry[2], entry[0].link))


def linked_documents(kind: str, markup: str) -> list[str]:
    return links(markup, LINKS[kind])


def meeting_of(path: str, item: Item) -> date:
    if path in EXTRA_STATEMENTS:
        return EXTRA_STATEMENTS[path]
    found = _DAY.search(Path(path).name)
    if found is None:
        raise ValueError(f"no day in {path}")
    return date(*(int(part) for part in found.groups()))


class Print(NamedTuple):
    version: str             # first_print or revised_<Last Update day>
    markup: str
    capture: Any
    opens: datetime
    evidence: AvailabilityEvidence


def _prints(recorder: RunRecorder, entry: dict[str, Any], opens: datetime,
            ) -> tuple[list[Print], str | None]:
    """The prints of one page, and why its first print is a Gap (None when it is not).

    Xinyue's rule (2026-11-28): the first print is the earliest release-day Wayback copy taken at
    or after the listing's time, or today's page if its Last Update is the release day (New
    York); it opens at the listing's time. Today's page, if it differs from that first print, is
    a version at the end of its Last Update day; with neither, the first print is a Gap and
    today's page opens at the end of its Last Update day.
    """
    today = recorder.load(entry["file"])
    markup = today.path.read_bytes().decode("utf-8")
    updated = last_update(markup)
    day = opens.astimezone(ZoneInfo(ZONE)).date()
    first: Print | None = None
    gap = None
    if entry.get("copy"):
        copied = recorder.load(entry["copy"])
        taken = copy_time(copied.url)
        copy_markup = read_copy(recorder.load, entry["copy"]).decode("utf-8")
        if taken >= opens and taken.astimezone(ZoneInfo(ZONE)).date() == day:
            first = Print("first_print", copy_markup, copied, opens, AvailabilityEvidence(
                "exact", "direct_public_time",
                f"{copied.url}#rule=release-day-copy-after-listing-time;sha256={copied.sha256}"))
        else:
            gap = "copy_not_of_the_release_day"
    if first is None and updated == day:
        first = Print("first_print", markup, today, opens, AvailabilityEvidence(
            "exact", "direct_public_time",
            f"{today.url}#rule=listing-time-last-update-{updated};sha256={today.sha256}"))
        gap = None
    if first is None:
        gap = gap or "last_update_after_release_day_and_no_release_day_copy"
    if first is not None and (first.markup is markup or page_text(first.markup) == page_text(markup)):
        return [first], None
    if updated is None or updated < day:
        raise ValueError("today's page gives no Last Update on or after its release day")
    revised = Print(f"revised_{updated.isoformat()}", markup, today, end_of_day(updated, ZONE),
                    AvailabilityEvidence("day", "direct_public_time",
                                         f"{today.url}#rule=last-update-{updated}-end-of-day;"
                                         f"sha256={today.sha256}", source_local_zone=ZONE))
    return ([first] if first else []) + [revised], gap


class FedFomcAdapter:
    """One Record per print of each statement, note, projections page and minutes, and one
    ``target_range`` row per statement."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start = date.fromisoformat(self.selection["start_day"])
        self.end = date.fromisoformat(self.selection["end_day"])
        self.only = set(self.selection.get("days", []))

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        if not self.only:
            days = [self.start + timedelta(n) for n in range((self.end - self.start).days + 1)]
            recorder.window({day.isoformat(): end_of_day(day, ZONE) for day in days})
        try:
            items = listing(recorder.load(self.selection["listing"]).path.read_bytes())
        except (OSError, ValueError) as error:
            recorder.gap(self.selection["listing"], f"listing_unavailable:{type(error).__name__}")
            return recorder.finish()
        # Each statement's predecessor in the listing, for a change the statement does not print.
        statements = [entry[0].link for entry in chosen_items(items, date.min, date.max, set())
                      if entry[1] == "statement"]
        self.previous = dict(zip(statements[1:], statements, strict=False))
        self.ranges: dict[str, tuple[float, float]] = {}
        for item, kind, opens in chosen_items(items, self.start, self.end, self.only):
            self._item(recorder, item, kind, opens)
        return recorder.finish()

    def _page(self, recorder: RunRecorder, path: str, period: str | None) -> dict[str, Any] | None:
        entry = self.selection["pages"].get(path)
        if entry is None:
            recorder.gap(path, "page_not_captured", period=period)
        return entry

    def _item(self, recorder: RunRecorder, item: Item, kind: str, opens: datetime) -> None:
        period = None if self.only else item.time.date().isoformat()
        entry = self._page(recorder, item.link, period)
        if entry is None:
            return
        try:
            markup = recorder.load(entry["file"]).path.read_bytes().decode("utf-8")
        except (OSError, ValueError) as error:
            recorder.gap(entry["file"], f"page_unavailable:{type(error).__name__}", period=period)
            return
        printed = printed_release_time(markup)
        if printed is not None and printed != (item.time.hour, item.time.minute):
            recorder.gap(entry["file"], "printed_release_time_disagrees_with_listing", period=period)
            return
        documents: list[tuple[str, str]] = []
        if kind == "statement":
            documents = [("statement", item.link)] + [
                ("implementation_note", path) for path in linked_documents("statement", markup)]
        else:
            found = linked_documents(kind, markup)
            if not found:
                recorder.gap(entry["file"], f"no_{kind}_page_linked", period=period)
                return
            documents = [(kind, path) for path in found]
            if kind == "minutes":
                for path in found:
                    linked = self.selection["pages"].get(path)
                    if linked is None:
                        continue
                    try:
                        page = recorder.load(linked["file"]).path.read_bytes().decode("utf-8")
                    except (OSError, ValueError):
                        continue        # its own document reports the Gap
                    documents += [("sep", extra) for extra in linked_documents("minutes_page", page)]
        texts: dict[str, list[Print]] = {}
        for doc_type, path in documents:
            texts[doc_type] = self._document(recorder, item, doc_type, path, opens, period)
        if kind == "statement":
            self._target_range(recorder, item, opens, texts, period)

    def _document(self, recorder: RunRecorder, item: Item, doc_type: str, path: str,
                  opens: datetime, period: str | None) -> list[Print]:
        entry = self._page(recorder, path, period)
        if entry is None:
            return []
        try:
            found, gap = _prints(recorder, entry, opens)
            meeting = meeting_of(path, item)
            bodies = [(made, page_text(made.markup)) for made in found]
        except (OSError, ValueError) as error:
            recorder.gap(entry["file"], f"page_not_read:{type(error).__name__}:{error}"[:200],
                         period=period)
            return []
        if gap:
            recorder.gap(entry.get("copy") or entry["file"], f"first_print:{gap}", period=period)
        key = Path(path).stem
        for index, (made, text) in enumerate(bodies):
            recorder.record(Record(
                record_id=f"{SOURCE_ID}:{key}:{made.version}", logical_key=key,
                vintage_key=made.version, payload_kind=doc_type, source_id=SOURCE_ID,
                archetype=ARCHETYPE, native_order=index, available_at=made.opens,
                availability=made.evidence, provenance=made.capture.as_provenance(),
                license_tag=LICENSE_TAG,
                payload={"meeting": meeting.isoformat(), "doc_type": doc_type,
                         "scheduled": meeting not in UNSCHEDULED, "print": made.version,
                         "title": _title(doc_type, meeting, item), "released": item.time.isoformat(),
                         "url": BASE_URL + path, "text": text}))
        return [made for made, _ in bodies]

    def _target_range(self, recorder: RunRecorder, item: Item, opens: datetime,
                      texts: dict[str, list[Print]], period: str | None) -> None:
        statements = texts.get("statement") or []
        notes = texts.get("implementation_note")
        if not statements or notes == []:
            return          # the document's Gap says why
        statement, note = statements[0], notes[0] if notes else None
        meeting = meeting_of(item.link, item)
        try:
            values = target_range(page_text(note.markup) if note else None,
                                  page_text(statement.markup))
        except ValueError as error:
            recorder.gap(item.link, f"target_range_not_recognised:{error}", period=period)
            return
        made = max((statement, *([note] if note else [])), key=lambda chosen: chosen.opens)
        self.ranges[item.link] = (values["lower"], values["upper"])
        before = self.ranges.get(self.previous.get(item.link, ""))
        if values["change_bp"] is None and before is not None:
            # Not printed ("decided to raise the target range ... to 1-1/2 to 1-3/4 percent"):
            # the move from the previous statement's range, when that statement was read here.
            values["change_bp"] = round((values["lower"] - before[0]) * 100)
            values["change_bp_from"] = "previous_statement"
        recorder.record(Record(
            record_id=f"{SOURCE_ID}:target_range:{meeting.isoformat()}",
            logical_key=f"target_range:{meeting.isoformat()}", vintage_key="announced",
            payload_kind="target_range", source_id=SOURCE_ID, archetype=ARCHETYPE,
            native_order=None, available_at=made.opens, availability=made.evidence,
            provenance=made.capture.as_provenance(), license_tag=LICENSE_TAG,
            payload={"meeting": meeting.isoformat(), "doc_type": "target_range",
                     "scheduled": meeting not in UNSCHEDULED, "print": made.version,
                     "released": item.time.isoformat(), "url": BASE_URL + item.link,
                     **values, "unit": "percent; change in basis points",
                     "label": "Federal funds target range"}))


def _title(doc_type: str, meeting: date, item: Item) -> str:
    names = {"statement": "FOMC statement", "implementation_note": "Implementation Note",
             "sep": "Summary of Economic Projections", "minutes": "FOMC minutes"}
    return f"{names[doc_type]}, meeting of {meeting.isoformat()} (released {item.time:%Y-%m-%d %H:%M} ET)"
