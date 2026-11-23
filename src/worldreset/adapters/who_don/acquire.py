"""Capture WHO listing pages, and the Wayback CDX listings the time rule reads, for a selection
(see README.md).

``SAMPLE`` is the small sample; ``backfill_selection.BACKFILL`` is the 2017-01..2026-08 backfill.
Disease Outbreak News is every notice displayed from ``start_day`` through ``end_day`` unless
``don_url_names`` is set. News items and speeches are only the UrlNames listed for those routes
(the hand-checked Emergency Committee and PHEIC items). After the listings, each item whose time
rule reads a first Wayback capture (``adapter.capture_days``) gets the CDX listing of its page's
captures over those days, one listing per URL its page has had.
"""

from __future__ import annotations

import functools
import json
import time
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from worldreset.adapters.capture import capture_url, load_capture, write_selection
from worldreset.adapters.wayback import (
    CdxRow,
    capture_copy,
    capture_listing,
    copy_time,
    read_copy,
    read_listing,
)
from worldreset.adapters.who_don.adapter import (
    OLD_SITE_END,
    OldListing,
    capture_days,
    display_day,
    item_key,
    named_by_old_slug,
    old_linked,
    old_listed,
    old_listing_pages,
    old_page_url,
    old_slugs,
    old_stamp,
    page_urls,
    premigration,
    stamp_time,
)

ROUTES = {
    "don": ("https://www.who.int/api/news/diseaseoutbreaknews",
            ("DonId,Title,OverrideTitle,TitleSuffix,UrlName,PublicationDateAndTime,"
             "PublicationDate,DateCreated,LastModified"),
            "don_url_names"),
    "newsitems": ("https://www.who.int/api/news/newsitems",
                  "UrlName,Title,PublicationDateAndTime,ItemDefaultUrl,NewsType",
                  "news_url_names"),
    "speeches": ("https://www.who.int/api/news/speeches",
                 "UrlName,Title,PublicationDateAndTime",
                 "speech_url_names"),
}
PAGE_SIZE = 100
# WHO answers HTTP 414 to a $filter naming the 82 backfill news UrlNames (a 10,985-character
# URL) and 200 to 60 of them (8,154 characters), so names are sent in chunks of this many.
NAMES_PER_REQUEST = 25
# A pause between WHO requests; the Wayback module paces the Archive's.
_PAUSE = 1.0
# How many captures of an old-site listing page after a notice's display day are read, in turn,
# for the first that links it (the index was captured several times a day in 2020, the year
# archives a few times a month).
WALK = 3
NAME_KEYS = ("don_url_names", "news_url_names", "speech_url_names", "pheic_url_names")

# The sample (captured 2026-11-13): a DON per time-rule branch (lag 0, lag 1, re-created and
# captured on D, re-created and not captured near D, migrated with its old page captured on D,
# migrated and first published a day after its date: 2019-DON176; migrated with a date-only stamp,
# 2019-DON169), the 2020-DON286 pair, an
# OverrideTitle with a TitleSuffix WHO does not show, the empty DonId;
# the Ebola DRC PHEIC declaration (first captured on D under its pre-October-2020 URL), the two
# Ebola Emergency Committee statements that share one UrlName, the press conference of 14 June
# 2019 stamped at Geneva midnight (2019-06-13T22:00Z), the Ebola DRC end (stamped at Geneva
# midnight, captured on its UTC day), and the 5 September 2025 briefing that ended the mpox PHEIC.
EBOLA_PHEIC = ("ebola-outbreak-in-the-democratic-republic-of-the-congo-declared-a-public-health-"
               "emergency-of-international-concern")
EBOLA_EC_STATEMENTS = ("statement-on-the-meeting-of-the-international-health-regulations-(2005)-"
                       "emergency-committee-for-ebola-virus-disease-in-the-democratic-republic-"
                       "of-the-congo")
PRESS_CONFERENCE_2019_06_14 = "emergency-committee-press-conference---14-june-2019"
EBOLA_PHEIC_END = "final-statement-on-the-8th-meeting-of-the-international-health-regulations"
BRIEFING_2025_09_05 = "who-director-general-s-opening-remarks-at-the-media-briefing---5-september-2025"
SAMPLE: dict[str, Any] = {
    "start_day": "2017-01-26",
    "end_day": "2026-05-16",
    "don_url_names": [
        "26-january-2017-mers-saudi-arabia-en", "06-july-2018-ebola-drc-en", "2019-DON169",
        "2019-DON176", "2020-DON286",
        "influenza-a(h1n2)-variant-virus-brazil", "human-infection-with-avian-influenza-a(h10n3)-china",
        "2022-DON352", "2024-DON514", "2026-DON602",
    ],
    "news_url_names": [EBOLA_PHEIC, EBOLA_EC_STATEMENTS, PRESS_CONFERENCE_2019_06_14,
                       EBOLA_PHEIC_END],
    "speech_url_names": [BRIEFING_2025_09_05],
    "pheic_url_names": [EBOLA_PHEIC, EBOLA_PHEIC_END, BRIEFING_2025_09_05],
}


def listing_url(route: str, selection: Mapping[str, Any], names: list[str] | None,
                skip: int) -> str:
    """One listing page for ``route``: display days ``start_day``..``end_day`` inclusive, and
    only the UrlNames ``names`` when given."""
    endpoint, fields, _ = ROUTES[route]
    parts = [
        f"PublicationDateAndTime ge {selection['start_day']}T00:00:00Z",
        f"PublicationDateAndTime le {selection['end_day']}T23:59:59Z",
    ]
    if names:
        parts.append("(" + " or ".join(f"UrlName eq '{name}'" for name in names) + ")")
    query = urlencode({
        "$select": fields,
        "$filter": " and ".join(parts),
        "$orderby": "PublicationDateAndTime",
        "$top": str(selection["page_size"]),
        "$skip": str(skip),
    })
    return f"{endpoint}?{query}"


def name_chunks(names: list[str] | None) -> list[list[str] | None]:
    """The UrlName lists of a route's requests: ``names`` in chunks, or one unfiltered request."""
    if names is None:
        return [None]
    return [names[start:start + NAMES_PER_REQUEST]
            for start in range(0, len(names), NAMES_PER_REQUEST)]


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save the listing pages and CDX listings ``selection`` names, and write ``selection.json``.

    A file already saved is reused, so a stopped run can be started again. Raises when WHO does
    not list a UrlName the selection names. WHO and the Archive ask for no contact address;
    ``contact_email`` is unused.
    """
    del contact_email
    checked = checked_selection(selection)
    root = Path(raw_root)
    pheic = set(checked.get("pheic_url_names", ()))
    captures: list[dict[str, str]] = []
    listed: list[tuple[str, dict[str, Any]]] = []
    for route, (_, _, names_key) in ROUTES.items():
        if route != "don" and names_key not in checked:
            continue
        names = checked.get(names_key)
        returned: set[str] = set()
        for number, chunk in enumerate(name_chunks(names)):
            for filename, items in _pages(root, route, checked, chunk, number):
                captures.append({"route": route, "filename": filename})
                listed.extend((route, item) for item in items)
                returned.update(item["UrlName"] for item in items)
        missing = sorted(set(names or ()) - returned)
        if missing:
            raise ValueError(f"WHO's {route} listing for {checked['start_day']}.."
                             f"{checked['end_day']} has no item named {missing}")
    today = datetime.now(UTC).date()
    for route, item in listed:
        is_pheic = item["UrlName"] in pheic
        days = capture_days(route, item, pheic=is_pheic)
        if days is None:
            continue
        key = item_key(route, item)
        urls = page_urls(route, item)
        filenames = [_listing(root, key, url, *days) for url in urls]
        if is_pheic and not any(row.statuscode == "200" for filename in filenames
                                for row in read_listing(root / filename)):
            # No capture on D or D+1: the rule opens the item at its first capture, on any day.
            later = days[1] + timedelta(days=1)
            filenames += [_listing(root, key, url, later, today) for url in urls]
        captures.extend({"route": "cdx", "filename": filename, "key": key}
                        for filename in filenames)
    notices = [item for route, item in listed if route == "don" and premigration(item)]
    if notices:
        captures += _old_site(root, notices, today)
    written = {**checked, "captures": captures}
    write_selection(root, written)
    return written


def _pages(root: Path, route: str, selection: Mapping[str, Any], names: list[str] | None,
           number: int) -> list[tuple[str, list[dict[str, Any]]]]:
    """Every page of one request, as (filename, items); ``$skip`` advances until a short page."""
    stem = f"{route}/page" if names is None else f"{route}/names-{number}-page"
    saved: list[tuple[str, list[dict[str, Any]]]] = []
    skip = 0
    while True:
        filename = f"{stem}-{skip}.json"
        artifact = capture_url(root, filename, listing_url(route, selection, names, skip))
        time.sleep(_PAUSE)
        items = json.loads(artifact.path.read_bytes())["value"]
        saved.append((filename, items))
        if len(items) < selection["page_size"]:
            return saved
        skip += selection["page_size"]


def _old_site(root: Path, notices: list[dict[str, Any]], today: date) -> list[dict[str, str]]:
    """The evidence of when each pre-migration notice first went up (README, Available-at).

    1. Its old page (slug from the UrlName, or from the listing pages: its year's archive as it
       stood after the year ended, else the copies below): the CDX listing of the page, and the
       copy of its first capture unless that falls on D; the copy's DC.date.published bounds the
       notice's first publication.
    2. Unless 1 shows it out on D: the old site's listing pages that listed it (its year's
       archive, the DON index, and for an Ebola notice the Ebola DRC page): from the CDX listing
       of each page over D's month and the three after it, the last capture on D, then the
       captures after D in turn, at most ``WALK``, until one links the notice.
    3. A notice with neither a capture nor a link of it gets the listing of today's page.
    """
    entries: list[dict[str, str]] = []
    load = functools.partial(load_capture, root)
    pages = old_listing_pages({display_day(item).year for item in notices})
    listings: dict[tuple[str, date], list[CdxRow]] = {}

    def rows_around(page: str, day: date) -> list[CdxRow]:
        """The page's captures from the start of ``day``'s month through three months after it
        (one CDX listing per page and month, saved once)."""
        start = day.replace(day=1)
        if (page, start) not in listings:
            end = min(date(start.year + (start.month + 3) // 12, (start.month + 3) % 12 + 1, 1)
                      - timedelta(days=1), OLD_SITE_END)
            filename = _listing(root, page, pages[page], start, end)
            entries.append({"route": "old-site-listing", "filename": filename})
            listings[page, start] = [row for row in read_listing(root / filename)
                                     if row.statuscode == "200"]
        return listings[page, start]

    shown: list[tuple[date, set[str]]] = []       # (capture day, slugs linked) of each copy
    listed: set[OldListing] = set()               # what the copies print beside each link
    copied: set[str] = set()

    def copy_page(page: str, row: CdxRow) -> set[str]:
        """Save one listing-page copy (once); the slugs it links."""
        copy = capture_copy(root, row.original, row.timestamp, f"{page}.html", digest=row.digest)
        if copy is None:
            return set()
        html = read_copy(load, copy.locator).decode("utf-8", "replace")
        if copy.locator not in copied:
            copied.add(copy.locator)
            entries.append({"route": "old-site-copy", "filename": copy.locator})
            shown.append((copy_time(copy.url).date(), old_linked(html)))
            listed.update(old_listed(html))
        return old_linked(html)

    def old_page(item: dict[str, Any], slug: str) -> list[datetime]:
        """The old page's CDX listing, and the copy of its first capture (for its stamp) unless
        that capture is on D; the times these show the notice out."""
        name, day = item["UrlName"], display_day(item)
        filename = _listing(root, name, old_page_url(slug), day, OLD_SITE_END)
        entries.append({"route": "cdx", "filename": filename, "key": name})
        rows = [row for row in read_listing(root / filename) if row.statuscode == "200"]
        if not rows or rows[0].time.date() <= day:
            return [row.time for row in rows[:1]]
        copy = capture_copy(root, rows[0].original, rows[0].timestamp, f"{name}.html",
                            digest=rows[0].digest)
        if copy is None:
            return [rows[0].time]
        entries.append({"route": "page-copy", "filename": copy.locator, "key": name})
        stamp = old_stamp(read_copy(load, copy.locator).decode("utf-8", "replace"))
        shown = stamp_time(stamp, item) if stamp is not None else None
        return [rows[0].time] + ([shown[0]] if shown else [])

    # A UrlName without its old slug ("2019-DON166"): the slug is on the year's archive, read as it
    # stood after the year ended (one copy per year), so that the notice's page is read first.
    for year in sorted({display_day(item).year for item in notices if not named_by_old_slug(item)}):
        page = f"year-{year}"
        later = [row for row in rows_around(page, date(year, 12, 1)) if row.time.year > year]
        if later:
            copy_page(page, later[0])
    for item in sorted(notices, key=display_day):
        name, day = item["UrlName"], display_day(item)
        # The old page first; the listing pages only when it does not show the notice out on D
        # (and, for a slug no listing page has shown yet, to find it).
        slugs = old_slugs(notices, listed)[name]
        evidence = [seen for slug in sorted(slugs) for seen in old_page(item, slug)]
        if not evidence or min(evidence).date() > day:
            for page in (f"year-{day.year}", "don-index", "ebola-drc-sitreps"):
                if page == "ebola-drc-sitreps" and "ebola" not in item["Title"].lower():
                    continue
                rows = rows_around(page, day)
                on_day = [row for row in rows if row.time.date() == day]
                after = [row for row in rows if row.time.date() > day]
                for row in on_day[-1:] + after[:WALK]:
                    if evidence and row.time >= min(evidence):
                        break               # no earlier than what the old page shows
                    if old_slugs(notices, listed)[name] & copy_page(page, row):
                        break
            if not slugs:
                slugs = old_slugs(notices, listed)[name]
                evidence = [seen for slug in sorted(slugs) for seen in old_page(item, slug)]
        if not evidence and not any(slugs & links for _, links in shown):
            filename = _listing(root, name, page_urls("don", item)[0], day, today)
            entries.append({"route": "cdx", "filename": filename, "key": name})
    return entries


def _listing(root: Path, key: str, url: str, start: date, end: date) -> str:
    """Save the CDX listing of ``url``'s captures from day ``start`` through ``end``; its
    filename names the item, the URL's folder (news-item, news-room-detail, ...) and the days."""
    folder = urlsplit(url).path.rsplit("/", 1)[0].strip("/").replace("/", "-")
    filename = f"cdx/{key}/{folder}.{start:%Y%m%d}-{end:%Y%m%d}.json"
    return capture_listing(root, url, filename, start=f"{start:%Y%m%d}", end=f"{end:%Y%m%d}")


def checked_selection(selection: Mapping[str, Any]) -> dict[str, Any]:
    """The selection as ``acquire`` reads it (without ``captures``): checked days and page size,
    the UrlName lists as given; every PHEIC name must be in a list that is fetched."""
    start = date.fromisoformat(selection["start_day"])
    end = date.fromisoformat(selection["end_day"])
    if start > end:
        raise ValueError("start_day is after end_day")
    page_size = int(selection.get("page_size", PAGE_SIZE))
    if not 1 <= page_size <= PAGE_SIZE:
        raise ValueError(f"page_size must be from 1 to {PAGE_SIZE}")
    checked: dict[str, Any] = {
        "start_day": start.isoformat(), "end_day": end.isoformat(), "page_size": page_size,
    }
    for key in NAME_KEYS:
        if key not in selection:
            continue
        names = selection[key]
        if not names or not all(isinstance(name, str) and name and "'" not in name
                                for name in names):
            raise ValueError(f"{key} must be a non-empty list of WHO UrlNames")
        checked[key] = list(names)
    unfetched = set(checked.get("pheic_url_names", ())) - set(
        checked.get("news_url_names", ())) - set(checked.get("speech_url_names", ()))
    if unfetched:
        raise ValueError(f"pheic_url_names not in news_url_names or speech_url_names: {sorted(unfetched)}")
    return checked
