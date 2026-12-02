"""Capture the FOMC's statements, Implementation Notes, projections and minutes for a selection
and write its selection.json.

The listing is the Board's press-release feed ``https://www.federalreserve.gov/json/ne-press.json``,
saved under a name of its own each run (``listing/ne-press-<UTC time>Z.json``). Every page read is
one that page links to, never a built URL (Xinyue, 2026-11-28): a listed item's page, the pages
it links to that the Source reads (``documents_of`` in ``adapter.py``), and from a minutes page
its projections addendum. A page whose Last Update is not its release day is the first print only
through a release-day Wayback copy, sought through ``wayback.py`` unless
``release_day_copies`` is false (for a machine the Archive refuses).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from worldreset.adapters.capture import capture_url, load_capture, write_selection
from worldreset.adapters.fed_fomc.adapter import chosen_items, linked_documents
from worldreset.adapters.fed_fomc.pages import BASE_URL, ZONE, last_update, listing
from worldreset.adapters.wayback import capture_copy, capture_listing, read_copy, read_listing

LISTING_URL = BASE_URL + "/json/ne-press.json"

# The sample in samples/fed-fomc/ (Xinyue, 2026-11-28): the Sunday 17:00 statement of 2020-03-15
# and its Implementation Note, the 75 bp hike of 2022-06-15 with its note and projections, and the
# minutes of the 2019-07-30/31 meeting (released 2019-08-21; July 2019 had no projections); and
# the statement before the hike (2022-05-04), from whose range the 75 bp the statement does not
# print is read.
SAMPLE: dict[str, Any] = {"start_day": "2019-08-21", "end_day": "2022-06-15",
                          "days": ["2019-08-21", "2020-03-15", "2022-05-04", "2022-06-15"]}


def _file(path: str) -> str:
    return "pages" + path


def _copy(raw_root: Path, path: str, opens: datetime) -> str | None:
    """The first Wayback copy of ``path`` taken on its release day (New York) at or after
    ``opens``, or None."""
    day = opens.astimezone(ZoneInfo(ZONE)).date()
    url = BASE_URL + path
    name = Path(path).name
    listed = capture_listing(raw_root, url, f"wayback-listings/{name}-{day:%Y%m%d}.json",
                             start=f"{day:%Y%m%d}", end=f"{day + timedelta(1):%Y%m%d}")
    for row in read_listing(Path(raw_root) / listed):
        if row.statuscode != "200" or row.time < opens or \
                row.time.astimezone(ZoneInfo(ZONE)).date() != day:
            continue
        copy = capture_copy(raw_root, url, row.timestamp, name, digest=row.digest,
                            complete=lambda body: b'id="lastUpdate"' in body)
        if copy is not None:
            return copy.locator
    return None


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Read the listing, capture each chosen item's pages and any release-day copies, then write
    selection.json. The Board asks for no contact header; ``contact_email`` is unused."""
    del contact_email
    raw_root = Path(raw_root)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    saved = capture_url(raw_root, f"listing/ne-press-{stamp}.json", LISTING_URL, timeout=120.0)
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    only = set(selection.get("days", []))
    pages: dict[str, dict[str, Any]] = {}

    def page(path: str, opens: datetime) -> str:
        if path not in pages:
            capture_url(raw_root, _file(path), BASE_URL + path, timeout=120.0)
            pages[path] = {"file": _file(path), "copy": None}
            markup = load_capture(raw_root, _file(path)).path.read_bytes().decode("utf-8")
            day = opens.astimezone(ZoneInfo(ZONE)).date()
            if last_update(markup) != day and selection.get("release_day_copies", True):
                copy = _copy(raw_root, path, opens)
                if copy is not None:
                    read_copy(lambda name: load_capture(raw_root, name), copy)   # it reads
                    pages[path]["copy"] = copy
        return load_capture(raw_root, _file(path)).path.read_bytes().decode("utf-8")

    for item, kind, opens in chosen_items(listing(saved.path.read_bytes()), start, end, only):
        markup = page(item.link, opens)
        for linked in linked_documents(kind, markup):
            linked_markup = page(linked, opens)
            for further in linked_documents("minutes_page", linked_markup) if kind == "minutes" else ():
                page(further, opens)
    result = {"start_day": start.isoformat(), "end_day": end.isoformat(),
              **({"days": sorted(only)} if only else {}),
              **({"release_day_copies": False} if selection.get("release_day_copies") is False else {}),
              "listing": saved.locator, "pages": pages}
    write_selection(raw_root, result)
    return result
