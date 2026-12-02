"""Capture the Iowa Electronic Markets pages of a selection and write its selection.json.

For each market: its info page (``/iem_market_info/<slug>/``), its prospectus page when the info
page links one, and one price-history page per month from the month it opened (or ``start_day``)
to the month it closed (or ``end_day``). The markets are those the selection names, or, when it
names none, every market the list pages link to (current, recent and historical markets, through
their group pages) that was open inside the selection's days.

Market_IDs between the lowest and highest listed one that no info page gives (CAN25_SS and
CAN25_WTA, 439-440, are on no list page) are probed: their price pages are fetched for the months
between the neighbouring listed markets' open and close, and kept when they name a market that
is not a test market.

Unless ``wayback`` is false, the Archive's listings of each prospectus URL and of the old
``/markets/pr_<market>.html`` page are saved with the first copy of each: the first time either
was seen dates the prospectus.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.iem_markets import pages
from worldreset.adapters.wayback import capture_copy, capture_listing, read_listing

LISTS = ("current-markets", "recent-markets", "historical-data")

# The sample in samples/iem-markets/: PRES20_WTA (Market_ID 384) in the month of the 2020
# election, Congress26 (442) in November 2025.
SAMPLE: dict[str, Any] = {
    "start_day": "2017-01-01", "end_day": "2026-08-31", "wayback": False, "probe": False,
    "markets": [{"slug": "pres20_wta", "months": ["2020-11"]},
                {"slug": "2026-u-s-congressional-control-winner-takes-all-market", "months": ["2025-11"]}],
}
BACKFILL: dict[str, Any] = {"start_day": "2017-01-01", "end_day": "2026-08-31", "wayback": True,
                            "probe": True, "markets": None}


def price_url(market_id: int, month: str) -> str:
    year, number = month.split("-")
    return pages.PRICE_URL.format(id=market_id, month=pages.MONTHS[int(number) - 1], year=year)


def months(first: date, last: date) -> Iterator[str]:
    year, month = first.year, first.month
    while (year, month) <= (last.year, last.month):
        yield f"{year:04d}-{month:02d}"
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def _slug(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def _listed_slugs(raw_root: Path) -> tuple[list[str], dict[str, str]]:
    """The info-page slugs the list pages reach, and the list pages captured."""
    captured: dict[str, str] = {}
    slugs: list[str] = []
    for name in LISTS:
        page = capture_url(raw_root, f"lists/{name}.html", f"{pages.BASE}/markets/{name}/")
        captured[name] = page.locator
        markup = page.path.read_text(errors="replace")
        found = pages.links(markup, "iem_market_info")
        for group in pages.links(markup, "market"):
            sub = capture_url(raw_root, f"lists/market-{_slug(group)}.html", group)
            captured[f"market-{_slug(group)}"] = sub.locator
            found += pages.links(sub.path.read_text(errors="replace"), "iem_market_info")
        slugs += [_slug(url) for url in found if _slug(url) not in slugs]
    return list(dict.fromkeys(slugs)), captured


def _wayback(raw_root: Path, url: str, name: str) -> dict[str, Any]:
    """The Archive's listing of ``url`` and its first successful copy, if any."""
    listing = capture_listing(raw_root, url, f"wayback-listings/{name}.json",
                              start="19980101", end="20271231")
    for row in read_listing(raw_root / listing):
        if row.statuscode == "200":
            copy = capture_copy(raw_root, row.original or url, row.timestamp, name,
                                digest=row.digest)
            if copy is not None:
                return {"listing": listing, "copy": copy.locator}
    return {"listing": listing, "copy": None}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the pages ``selection`` names and write selection.json. The IEM asks for no
    contact header."""
    del contact_email
    raw_root = Path(raw_root)
    start = date.fromisoformat(selection["start_day"])
    end = min(date.fromisoformat(selection["end_day"]), datetime.now(UTC).date())
    wayback = selection.get("wayback", True)
    named = selection.get("markets")
    lists: dict[str, str] = {}
    if named is None:
        slugs, lists = _listed_slugs(raw_root)
        wanted = [{"slug": slug, "months": None} for slug in slugs]
    else:
        wanted = [dict(entry) for entry in named]
    markets: list[dict[str, Any]] = []
    for entry in wanted:
        slug = entry["slug"]
        url = f"{pages.BASE}/iem_market_info/{slug}/"
        page = capture_url(raw_root, f"info/{slug}.html", url)
        info = pages.info(url, page.path.read_text(errors="replace"))
        if info.market.lower().startswith("test"):
            continue
        first = max(start, info.opens.date() if info.opens else start)
        last = min(end, info.closes.date() if info.closes else end)
        if first > last:
            continue                    # closed before the selection's days, or opens after
        result: dict[str, Any] = {"slug": slug, "info": page.locator, "market": info.market,
                                  "market_id": info.market_id, "prospectus": None}
        if info.prospectus:
            result["prospectus"] = capture_url(raw_root, f"prospectus/{slug}.html",
                                               info.prospectus).locator
        if wayback:
            old = f"{pages.BASE}/markets/pr_{info.market}.html"
            result["wayback"] = {"old_page": _wayback(raw_root, old, f"pr_{info.market}.html")}
            if info.prospectus:
                result["wayback"]["prospectus"] = _wayback(raw_root, info.prospectus,
                                                           f"prospectus-{slug}.html")
        chosen = entry.get("months") or list(months(first, last))
        result["prices"] = {
            month: capture_url(raw_root, f"prices/{info.market_id}/{month}.html",
                               price_url(info.market_id, month)).locator
            for month in chosen}
        markets.append(result)
    probed = _probe(raw_root, markets, start, end) if selection.get("probe") else []
    result = {"start_day": start.isoformat(), "end_day": end.isoformat(),
              "markets": markets, "probed": probed, "lists": lists,
              **({"wayback": False} if not wayback else {}),
              **({"named": True} if named is not None else {})}
    write_selection(raw_root, result)
    return result


def _probe(raw_root: Path, markets: list[dict[str, Any]], start: date,
           end: date) -> list[dict[str, Any]]:
    """Price pages of the Market_IDs between listed ones that no info page gives.

    Market_IDs are given in order, so an unlisted one opened between its listed neighbours'
    open dates: its months are walked from the lower neighbour's open to the first month with
    rows, and on until a month without rows (a market prints a row every day it is open, traded
    or not) or ``end``.
    """
    opens: dict[int, date] = {}
    for market in markets:
        info = pages.info("", (raw_root / market["info"]).read_text(errors="replace"))
        opens[info.market_id] = info.opens.date() if info.opens else start
    ids = sorted(opens)
    found: list[dict[str, Any]] = []
    for low, high in pairwise(ids):
        for market_id in range(low + 1, high):
            if market_id in opens:
                continue
            kept: dict[str, str] = {}
            name = ""
            for month in months(max(start, opens[low]), end):
                if not kept and month > f"{opens[high]:%Y-%m}":
                    break                   # never opened before its upper neighbour
                page = capture_url(raw_root, f"prices/{market_id}/{month}.html",
                                   price_url(market_id, month))
                markup = page.path.read_text(errors="replace")
                rows, _ = pages.prices(markup)
                if not rows:
                    if kept:
                        break
                    continue
                name = name or pages.price_market(markup)
                kept[month] = page.locator
            if kept and name and not re.match(r"test", name, re.IGNORECASE):
                found.append({"market": name, "market_id": market_id, "prices": kept})
    return found
