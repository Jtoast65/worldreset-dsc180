"""Reddit submissions and comments from Arctic Shift archive API pages (see README.md).

One Record per submission and per comment of the selected subreddits and UTC days, as the
archive captured it. Reddit's ``edited`` field says which version the captured text is:
``false``, the text as posted, visible from ``created_utc``; an epoch, the version after that
edit, visible from the edit time, which must lie between ``created_utc`` and the archive's
``retrieved_on``; ``true`` with no time, a Gap. This holds however late the archive captured an
item (within minutes of posting since 2023-07 for comments and 2023-11 for submissions, weeks to
years late before): a late capture misses what was deleted meanwhile but never moves a kept
item's time. An item deleted or removed at that capture gives no Record, nor does one whose text
the archive restored at its second fetch, about 36 h later (``_meta.was_initially_deleted``):
when that text became public is not recorded. Nothing that changes after posting
(score, comment count, flair, awards, moderation state) and nothing about the author reaches a
Record: the payload is built from an allowlist (``PAYLOAD_KEYS``), and ``retrieved_on`` is read
only to bound an edit time.

Each page is a filtered copy of the API's answer: ``acquire.py`` removes every key whose name
starts with ``author``, at any depth, before saving it, and records it under its request URL plus
``#without=author*`` (``FILTERED``). The Adapter refuses a page that is not such a copy.

A selection names subreddits, a range of UTC days and the kinds, or a list of such ``parts``.
Each (kind, subreddit, day) is one stream of API pages saved by ``acquire.py`` as
``<kind>s/<subreddit>/<day>/page-NNNN.json``. The Adapter checks each page's request URL against
its stream and the page before it, and reads the next page only while the last one was full, so
a chain cut short is a Gap, never a silent loss.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from html import unescape
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import NativeCopies, RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "reddit"
ARCHETYPE = "discussion_thread"
ADAPTER_VERSION = "reddit-arctic-shift-v1"   # raise it whenever a parsing or time rule changes
LICENSE_TAG = "reddit-user-content:arctic-shift-archive:no-license-stated"

API = "https://arctic-shift.photon-reddit.com/api"
ENDPOINTS = {"submission": "posts", "comment": "comments"}          # kind -> API endpoint
DIRECTORIES = {"submission": "submissions", "comment": "comments"}  # kind -> capture directory
PREFIXES = {"submission": "t3", "comment": "t1"}                    # kind -> Reddit fullname prefix
REDDIT = "https://www.reddit.com"
# Bodies Reddit shows in place of deleted or removed text: there is no text to replay.
GONE = frozenset({"[deleted]", "[removed]"})
# Every page is saved without the author fields of its items, so its URL names that derivation:
# the request URL plus this fragment, never the bare API URL, which serves other bytes.
FILTERED = "#without=author*"
CAPTURE_FILTER = ("each item's keys named author* (at any depth, and any _meta key naming an "
                  "author) removed before saving; each page's URL is its request URL + " + FILTERED)
# Why an item gives no Record (extras): deleted or removed when the archive captured it, or
# hidden then and restored by the archive's second fetch at a time nothing records.
GONE_REASONS = ("deleted_or_removed", "restored_later")
# Every key a payload may hold. Score, votes, comment counts, awards, flair, NSFW and moderation
# flags, the author and the archive's own fields (retrieved_on, _meta) never enter a Record;
# retrieved_on is read only to check an edit time.
PAYLOAD_KEYS = frozenset({
    "id", "fullname", "kind", "subreddit", "title", "text", "url", "domain", "is_self",
    "thread_id", "parent_id", "permalink_url", "created_utc", "edited_at",
})

_SUBREDDIT = re.compile(r"[A-Za-z0-9_]{2,21}")
_ID = re.compile(r"[0-9a-z]{1,16}")
_FULLNAME = re.compile(r"t[13]_[0-9a-z]{1,16}")


def page_name(kind: str, subreddit: str, day: date, number: int) -> str:
    """Where ``acquire.py`` saves page ``number`` (from 1) of one stream under the raw root."""
    return f"{DIRECTORIES[kind]}/{subreddit}/{day.isoformat()}/page-{number:04d}.json"


def day_bounds(day: date) -> tuple[int, int]:
    """The epoch seconds at which a UTC day and the next one begin."""
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    return start, start + 86400


PART_KEYS = frozenset({"subreddits", "start_day", "end_day", "kinds"})


def read_selection(selection: Mapping[str, Any]) -> list[tuple[date, str, str]]:
    """The (day, subreddit, kind) streams a selection names, by day and then in the selection's
    order; ValueError says what is wrong.

    A selection is one part (``subreddits``, ``start_day``, ``end_day``, optional ``kinds``) or
    ``{"parts": [part, ...]}``, so one run can read, say, comments of one subreddit and only the
    submissions of another. No stream may be named twice.
    """
    if "parts" in selection:
        parts = selection["parts"]
        if PART_KEYS & set(selection):
            raise ValueError("a selection with 'parts' names its subreddits and days only inside them")
        if (not isinstance(parts, list) or not parts
                or not all(isinstance(part, Mapping) for part in parts)):
            raise ValueError("selection 'parts' must list parts, each with 'subreddits', "
                             "'start_day', 'end_day' and optionally 'kinds'")
    else:
        parts = [selection]
    streams: list[tuple[date, str, str]] = []
    named: set[tuple[date, str, str]] = set()
    for part in parts:
        subreddits, days, kinds = read_part(part)
        for day in days:
            for subreddit in subreddits:
                for kind in kinds:
                    if (day, subreddit.lower(), kind) in named:
                        raise ValueError(f"selection names r/{subreddit} {kind}s on {day} twice")
                    named.add((day, subreddit.lower(), kind))
                    streams.append((day, subreddit, kind))
    return sorted(streams, key=lambda stream: stream[0])       # stable: same day keeps its order


def without_authors(value: Any, *, meta: bool = False) -> Any:
    """``value`` without any dict key whose name starts with ``author``, at any depth (a
    crosspost's own item, a media embed), nor, under ``_meta``, any key naming an author. Text is
    left as it is: a "u/name" written in a body is content."""
    if isinstance(value, dict):
        return {key: without_authors(item, meta=meta or key == "_meta") for key, item in value.items()
                if not (key.startswith("author") or (meta and "author" in key))}
    if isinstance(value, list):
        return [without_authors(item, meta=meta) for item in value]
    return value


def read_part(part: Mapping[str, Any]) -> tuple[list[str], list[date], list[str]]:
    """The subreddits, the UTC days and the kinds one part names; ValueError says what is wrong.
    Any day is accepted: the time rule does not depend on how late the archive captured it."""
    subreddits = part.get("subreddits")
    if (not isinstance(subreddits, list) or not subreddits
            or not all(isinstance(name, str) and _SUBREDDIT.fullmatch(name) for name in subreddits)
            or len({name.lower() for name in subreddits}) != len(subreddits)):
        raise ValueError("selection 'subreddits' must list distinct subreddit names without r/, "
                         "e.g. ['worldnews']")
    try:
        start, end = date.fromisoformat(part["start_day"]), date.fromisoformat(part["end_day"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("selection needs 'start_day' and 'end_day', UTC days such as '2026-08-15'") from None
    if end < start:
        raise ValueError("selection 'end_day' is before 'start_day'")
    kinds = part.get("kinds", list(ENDPOINTS))
    if (not isinstance(kinds, list) or not kinds or len(set(kinds)) != len(kinds)
            or any(kind not in ENDPOINTS for kind in kinds)):
        raise ValueError("selection 'kinds' must list 'submission', 'comment' or both")
    return subreddits, [start + timedelta(days=n) for n in range((end - start).days + 1)], kinds


class InvalidPage(ValueError):
    """A page that is not the next page of its stream, or holds no item list."""


class InvalidArtifact(ValueError):
    """A page that is not a filtered copy: its URL lacks ``FILTERED`` or an item keeps an author
    key, so its bytes are not what its URL names."""


class InvalidItem(ValueError):
    """An item of a page that cannot become a Record; the message is the reason's detail."""


class EditedWithoutTime(ValueError):
    """``edited: true``: the archived text is an edited version, but the edit time is unknown."""


class EditTimeInconsistent(ValueError):
    """An edit time before the item's creation or after the archive retrieved it: the archived
    text cannot be that version, so neither time can be trusted."""


class Gone(ValueError):
    """No text to replay: the message is one of ``GONE_REASONS``."""


@dataclass
class _Tally:
    """Source-specific counts for the Adapter-run Manifest's extras (each item once)."""

    pages_read: int = 0
    # reason -> kind -> fullnames
    gone: dict[str, dict[str, set[str]]] = field(
        default_factory=lambda: {reason: {kind: set() for kind in ENDPOINTS} for reason in GONE_REASONS})
    edited: dict[str, set[str]] = field(default_factory=lambda: {kind: set() for kind in ENDPOINTS})
    outside: set[str] = field(default_factory=set)
    reported: set[tuple[str, str]] = field(default_factory=set)   # (locator, reason) already a Gap

    def extras(self) -> dict[str, Any]:
        return {"route": API, "capture_filter": CAPTURE_FILTER, "pages_read": self.pages_read,
                **{reason: {kind: len(ids) for kind, ids in kinds.items()}
                   for reason, kinds in self.gone.items()},
                "edited_when_archived": {kind: len(ids) for kind, ids in self.edited.items()},
                "outside_window": len(self.outside)}


class RedditAdapter:
    """Read the selected subreddit-days' API pages and emit one Record per item with text."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.streams = read_selection(self.selection)
        self.days = sorted({day for day, _, _ in self.streams})

    def run(self, *, run_id: str) -> AdapterRun:
        # How many items a day holds is unknown until its pages are read: no expected count.
        # The discovery cursor is the last selected day; the next discovery starts after it.
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.days[-1].isoformat())
        if self._one_window():
            recorder.window({day.isoformat(): end_of_day(day, "UTC") for day in self.days})
        copies: NativeCopies[Record] = recorder.native_copies()
        tally = _Tally()
        for day, subreddit, kind in self.streams:
            self._read_stream(recorder, copies, tally, kind, subreddit, day)
        kept = copies.kept()
        created = {record.logical_key: _created(record) for record in kept}
        for record in kept:
            payload = record.payload
            if record.payload_kind == "comment":
                elders = (created.get(f"t3_{payload['thread_id']}"), created.get(payload["parent_id"]))
                if any(elder is not None and elder > _created(record) for elder in elders):
                    # A reply cannot predate what it replies to: the archive's times are wrong.
                    recorder.raw_only_row(record.logical_key, "created_before_its_thread_or_parent",
                                          period=_created(record).date().isoformat())
                    continue
            recorder.record(record)
            if payload["edited_at"]:
                tally.edited[record.payload_kind].add(record.logical_key)
        return recorder.finish(extras=tally.extras())

    def _one_window(self) -> bool:
        """Whether every selected (subreddit, kind) covers the same contiguous days: only then
        does the end of a day mean every stream is complete up to it, so only then does the run
        state a complete-coverage frontier."""
        covered: dict[tuple[str, str], set[date]] = {}
        for day, subreddit, kind in self.streams:
            covered.setdefault((subreddit.lower(), kind), set()).add(day)
        return ((self.days[-1] - self.days[0]).days + 1 == len(self.days)
                and all(days == set(self.days) for days in covered.values()))

    def _read_stream(self, recorder: RunRecorder, copies: NativeCopies[Record], tally: _Tally,
                     kind: str, subreddit: str, day: date) -> None:
        """Read one stream's pages in order; the chain ends at the first page that is not full."""
        period = day.isoformat()
        start, end = day_bounds(day)
        previous_last: int | None = None
        number = 1
        while True:
            name = page_name(kind, subreddit, day, number)
            try:
                capture = recorder.load(name)
            except FileNotFoundError:
                # The page before was full, so this one should exist.
                recorder.gap(name, "capture_unavailable:FileNotFoundError" if number == 1
                             else "page_chain_truncated", period=period)
                return
            except (OSError, ValueError, KeyError, TypeError) as error:
                recorder.gap(name, f"capture_unavailable:{type(error).__name__}", period=period)
                return
            try:
                items, limit = _page(capture, kind, subreddit, day, previous_last)
            except InvalidPage as error:
                recorder.gap(name, f"invalid_page:{error}", period=period)
                return
            except InvalidArtifact as error:
                recorder.gap(name, f"invalid_artifact:{error}", period=period)
                return
            tally.pages_read += 1
            last: int | None = None
            for index, item in enumerate(items):
                created = _epoch(item.get("created_utc")) if isinstance(item, dict) else None
                if created is not None:
                    last = created if last is None else max(last, created)
                if created is not None and not start <= created < end:
                    tally.outside.add(f"{PREFIXES[kind]}_{item.get('id')}")
                    continue
                self._item(recorder, copies, tally, item, kind, subreddit, capture,
                           f"{name}#item={index}", period)
            if len(items) < limit:
                return
            if last is None:
                recorder.gap(name, "invalid_page:no_item_times", period=period)
                return
            previous_last, number = last, number + 1

    @staticmethod
    def _item(recorder: RunRecorder, copies: NativeCopies[Record], tally: _Tally, item: Any,
              kind: str, subreddit: str, capture: CapturedArtifact, where: str, period: str) -> None:
        """Offer one item as a Record, or count it as gone, or report it as a raw-only row."""
        native = item.get("id") if isinstance(item, dict) else None
        locator = f"{PREFIXES[kind]}_{native}" if isinstance(native, str) and _ID.fullmatch(native) else where
        try:
            record = _record(item, kind, subreddit, capture)
        except Gone as reason:
            tally.gone[str(reason)][kind].add(locator)
            return
        except (EditedWithoutTime, EditTimeInconsistent, InvalidItem) as error:
            reason = ("edited_without_time" if isinstance(error, EditedWithoutTime)
                      else f"edit_time_inconsistent:{error}" if isinstance(error, EditTimeInconsistent)
                      else f"invalid_item:{error}")
            if (locator, reason) not in tally.reported:      # overlapping pages repeat items
                tally.reported.add((locator, reason))
                recorder.raw_only_row(locator, reason, period=period)
            return
        # One version of one item must have one content, whichever page it was read from.
        copies.add(record.record_id, (record.available_at, record.payload), record, period=period)


def _page(capture: CapturedArtifact, kind: str, subreddit: str, day: date,
          previous_last: int | None) -> tuple[list[Any], int]:
    """The items and the requested limit of one page, after checking its request URL.

    The archive's ``after`` and ``before`` are exclusive bounds on ``created_utc``. The first page
    must start before the day; each later page must start before the last item of the page
    before it, so items sharing that second are read again rather than skipped.
    """
    start, end = day_bounds(day)
    parts = urlsplit(capture.requested_url)
    query = {key: values[-1] for key, values in parse_qs(parts.query).items()}
    try:
        after, limit = int(query["after"]), int(query["limit"])
    except (KeyError, ValueError):
        raise InvalidPage("url_not_this_stream") from None
    if (f"{parts.scheme}://{parts.netloc}{parts.path}" != f"{API}/{ENDPOINTS[kind]}/search"
            or query.get("subreddit", "").lower() != subreddit.lower()
            or query.get("before") != str(end) or query.get("sort") != "asc"
            or not 1 <= limit <= 100):
        raise InvalidPage("url_not_this_stream")
    if after >= (start if previous_last is None else previous_last):
        raise InvalidPage("after_skips_items")
    if capture.url != capture.requested_url + FILTERED:
        raise InvalidArtifact("not_a_filtered_copy")
    try:
        body = json.loads(capture.path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise InvalidPage("not_json") from None
    items = body.get("data") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise InvalidPage("no_data_list")
    if without_authors(items) != items:
        # An unfiltered capture never enters, whatever its URL says.
        raise InvalidArtifact("author_keys")
    if len(items) > limit:
        raise InvalidPage("more_items_than_limit")
    return items, limit


def _record(item: Any, kind: str, subreddit: str, capture: CapturedArtifact) -> Record:
    """One item as a Record; raises Gone, EditedWithoutTime, EditTimeInconsistent or InvalidItem."""
    if not isinstance(item, dict):
        raise InvalidItem("not_an_object")
    native = item.get("id")
    if not isinstance(native, str) or not _ID.fullmatch(native):
        raise InvalidItem("id")
    created = _epoch(item.get("created_utc"))
    if created is None:
        raise InvalidItem("created_utc")
    name = item.get("subreddit")
    if not isinstance(name, str) or name.lower() != subreddit.lower():
        raise InvalidItem("subreddit")
    text = item.get("selftext" if kind == "submission" else "body")
    if not isinstance(text, str) or (kind == "comment" and not text.strip()):
        raise InvalidItem("text")
    meta = item.get("_meta")
    if isinstance(meta, dict) and meta.get("was_initially_deleted") is True:
        # Hidden when the archive first fetched it; the text is the second fetch's, about 36 h
        # later, and when it became public in between is not recorded (Arctic Shift's
        # file_content_explanations.md, 2023-11+).
        raise Gone("restored_later")
    if text.strip() in GONE or (kind == "submission" and item.get("removed_by_category") is not None):
        # Deleted or removed when the archive captured it. A link post has no body to show it,
        # but its removed_by_category keeps the first fetch's value (the second fetch does not
        # update it), so a post removed seconds after posting is never replayed as public.
        raise Gone("deleted_or_removed")
    edited = item.get("edited")
    if edited is True:
        raise EditedWithoutTime()
    if edited is not False and _seconds(edited) is None:
        raise InvalidItem("edited")
    fullname = f"{PREFIXES[kind]}_{native}"
    created_at = datetime.fromtimestamp(created, UTC)
    # One fragment: the page's own (the filter it names) and then where the evidence is in it.
    page, _, derivation = capture.url.partition("#")
    reference = f"{page}#{derivation + ';' if derivation else ''}id={fullname};created_utc={created}"
    if edited is False:
        # The archived text is the text as posted: public from its creation.
        available_at, version, vintage, edited_at = created_at, created, "created", None
    else:
        # The archived text is the version after the last edit, public from the edit; the text
        # as first posted is not in the archive. The archive can only hold a version that existed
        # when it retrieved the item, so the edit lies between creation and retrieval.
        retrieved = _seconds(item.get("retrieved_on"))
        if retrieved is None:
            raise InvalidItem("retrieved_on")
        if edited < created:
            raise EditTimeInconsistent("before_created")
        if edited > retrieved:
            raise EditTimeInconsistent("after_retrieved")
        available_at = datetime.fromtimestamp(edited, UTC)
        version = math.ceil(edited)
        vintage, edited_at = f"edited-{version}", available_at.isoformat()
        reference += f";edited={_seconds(edited)}"
    payload: dict[str, Any] = {"id": native, "fullname": fullname, "kind": kind, "subreddit": name}
    if kind == "submission":
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise InvalidItem("title")
        url, domain = item.get("url"), item.get("domain")
        payload.update(title=unescape(title), text=unescape(text),
                       url=unescape(url) if isinstance(url, str) and url else None,
                       domain=domain if isinstance(domain, str) and domain else None,
                       is_self=item.get("is_self") is True, thread_id=native)
    else:
        link, parent = item.get("link_id"), item.get("parent_id")
        if not (isinstance(link, str) and link.startswith("t3_") and _FULLNAME.fullmatch(link)):
            raise InvalidItem("link_id")
        if not (isinstance(parent, str) and _FULLNAME.fullmatch(parent)):
            raise InvalidItem("parent_id")
        payload.update(text=unescape(text), thread_id=link[3:], parent_id=parent)
    permalink = item.get("permalink")
    if not (isinstance(permalink, str) and permalink.startswith(f"/r/{name}/")):
        permalink = (f"/r/{name}/comments/{native}/" if kind == "submission"
                     else f"/r/{name}/comments/{payload['thread_id']}/_/{native}/")
    payload.update(permalink_url=REDDIT + permalink, created_utc=created_at.isoformat(),
                   edited_at=edited_at)
    return Record(
        record_id=f"{SOURCE_ID}:{fullname}:{vintage}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=fullname, vintage_key=vintage, native_order=version, available_at=available_at,
        availability=AvailabilityEvidence("exact", "source_declared_time", reference),
        payload_kind=kind, payload=payload, provenance=capture.as_provenance(),
        license_tag=LICENSE_TAG,
    )


def _epoch(value: Any) -> int | None:
    """Whole epoch seconds (``created_utc`` is an integer, sometimes written as 1.7e9 float)."""
    seconds = _seconds(value)
    return int(seconds) if seconds is not None and float(seconds).is_integer() else None


def _seconds(value: Any) -> int | float | None:
    """A finite, positive epoch time in seconds; None for anything else (booleans included)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return int(value) if float(value).is_integer() else value


def _created(record: Record) -> datetime:
    return datetime.fromisoformat(record.payload["created_utc"])
