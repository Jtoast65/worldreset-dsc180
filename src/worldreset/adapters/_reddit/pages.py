"""Arctic Shift API pages: where they are saved, how a chain of them is checked, how it is read.

Each (subreddit, UTC day) of a Source's kind is one stream of API pages saved by ``acquire.py`` as
``<kind>s/<subreddit>/<day>/page-NNNN.json``. ``read_streams`` checks each page's request URL
against its stream and the page before it, and reads the next page only while the last one was
full, so a chain cut short is a Gap, never a silent loss. Items sharing the last second of a page
come again on the next one; their identical copies collapse into one.

Each page is a filtered copy of the API's answer: ``acquire.py`` removes every key whose name
starts with ``author``, at any depth, before saving it, and records it under its request URL plus
``#without=author*`` (``FILTERED``). A page that is not such a copy is refused.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

from worldreset.adapters._reddit.items import (
    GONE_REASONS,
    ID,
    PREFIXES,
    ArchivedItem,
    EditedWithoutTime,
    EditTimeInconsistent,
    Gone,
    InvalidItem,
    epoch,
    parse_item,
)
from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import NativeCopies, RunRecorder

API = "https://arctic-shift.photon-reddit.com/api"
ENDPOINTS = {"submission": "posts", "comment": "comments"}          # kind -> API endpoint
DIRECTORIES = {"submission": "submissions", "comment": "comments"}  # kind -> capture directory
# Every page is saved without the author fields of its items, so its URL names that derivation:
# the request URL plus this fragment, never the bare API URL, which serves other bytes.
FILTERED = "#without=author*"
CAPTURE_FILTER = ("each item's keys named author* (at any depth, and any _meta key naming an "
                  "author) removed before saving; each page's URL is its request URL + " + FILTERED)


def page_name(kind: str, subreddit: str, day: date, number: int) -> str:
    """Where ``acquire.py`` saves page ``number`` (from 1) of one stream under the raw root."""
    return f"{DIRECTORIES[kind]}/{subreddit}/{day.isoformat()}/page-{number:04d}.json"


def day_bounds(day: date) -> tuple[int, int]:
    """The epoch seconds at which a UTC day and the next one begin."""
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    return start, start + 86400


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


class InvalidPage(ValueError):
    """A page that is not the next page of its stream, or holds no item list."""


class InvalidArtifact(ValueError):
    """A page that is not a filtered copy: its URL lacks ``FILTERED`` or an item keeps an author
    key, so its bytes are not what its URL names."""


@dataclass
class Tally:
    """Counts for the Adapter-run Manifest's extras (each item once). ``edited`` is filled by the
    Source with the items its Records use."""

    pages_read: int = 0
    # reason -> fullnames
    gone: dict[str, set[str]] = field(default_factory=lambda: {reason: set() for reason in GONE_REASONS})
    edited: set[str] = field(default_factory=set)
    outside: set[str] = field(default_factory=set)
    reported: set[tuple[str, str]] = field(default_factory=set)   # (locator, reason) already a Gap

    def extras(self) -> dict[str, Any]:
        return {"route": API, "capture_filter": CAPTURE_FILTER, "pages_read": self.pages_read,
                **{reason: len(ids) for reason, ids in self.gone.items()},
                "edited_when_archived": len(self.edited), "outside_window": len(self.outside)}


def read_streams(recorder: RunRecorder, kind: str,
                 streams: list[tuple[date, str]]) -> tuple[list[ArchivedItem], Tally]:
    """Every item with text to replay in the selected streams' pages, each version once, in the
    order first read; items that are gone are counted, unusable ones are raw-only Gaps."""
    copies: NativeCopies[ArchivedItem] = recorder.native_copies()
    tally = Tally()
    for day, subreddit in streams:
        _read_stream(recorder, copies, tally, kind, subreddit, day)
    return copies.kept(), tally


def _read_stream(recorder: RunRecorder, copies: NativeCopies[ArchivedItem], tally: Tally,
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
            items, limit = check_page(capture, kind, subreddit, day, previous_last)
        except InvalidPage as error:
            recorder.gap(name, f"invalid_page:{error}", period=period)
            return
        except InvalidArtifact as error:
            recorder.gap(name, f"invalid_artifact:{error}", period=period)
            return
        tally.pages_read += 1
        last: int | None = None
        for index, item in enumerate(items):
            created = epoch(item.get("created_utc")) if isinstance(item, dict) else None
            if created is not None:
                last = created if last is None else max(last, created)
            if created is not None and not start <= created < end:
                tally.outside.add(f"{PREFIXES[kind]}_{item.get('id')}")
                continue
            _item(recorder, copies, tally, item, kind, subreddit, capture, f"{name}#item={index}", period)
        if len(items) < limit:
            return
        if last is None:
            recorder.gap(name, "invalid_page:no_item_times", period=period)
            return
        previous_last, number = last, number + 1


def _item(recorder: RunRecorder, copies: NativeCopies[ArchivedItem], tally: Tally, item: Any,
          kind: str, subreddit: str, capture: CapturedArtifact, where: str, period: str) -> None:
    """Offer one item as an ArchivedItem, or count it as gone, or report it as a raw-only row."""
    native = item.get("id") if isinstance(item, dict) else None
    locator = f"{PREFIXES[kind]}_{native}" if isinstance(native, str) and ID.fullmatch(native) else where
    try:
        parsed = parse_item(item, kind, subreddit, capture)
    except Gone as reason:
        tally.gone[str(reason)].add(locator)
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
    copies.add(f"{parsed.fullname}:{parsed.vintage}", (parsed.available_at, parsed.payload), parsed,
               period=period)


def check_page(capture: CapturedArtifact, kind: str, subreddit: str, day: date,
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
