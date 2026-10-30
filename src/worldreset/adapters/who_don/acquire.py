"""Capture WHO listing pages and Wayback CDX rows for a selection (see README.md).

``SAMPLE`` is the small sample. A backfill passes a wider ``start_day``/``end_day``. Disease
Outbreak News is every notice in that range unless ``don_url_names`` is set. News items and
speeches are only the UrlNames listed for those routes (the hand-checked Emergency Committee
and PHEIC items). Each item's earliest CDX capture is saved beside the listing page.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from worldreset.adapters.capture import (
    capture_url,
    contact_headers,
    record_capture,
    write_selection,
)
from worldreset.adapters.who_don.adapter import page_url

ROUTES = {
    "don": ("https://www.who.int/api/news/diseaseoutbreaknews",
            ("DonId,Title,OverrideTitle,TitleSuffix,UrlName,PublicationDateAndTime,"
             "PublicationDate,DateCreated,LastModified"),
            "don_url_names"),
    "newsitems": ("https://www.who.int/api/news/newsitems",
                  "UrlName,Title,PublicationDateAndTime,ItemDefaultUrl,NewsType",
                  "news_url_names"),
    "speeches": ("https://www.who.int/api/news/speeches",
                 "UrlName,Title,Subtitle,PublicationDateAndTime,ItemDefaultUrl",
                 "speech_url_names"),
}
PAGE_SIZE = 100
_MAX_PAGES = 100
_ATTEMPTS = 6
_PAUSE = 1.0
_CDX_PAUSE = 2.5
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}$")
_URL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_().-]*$")
_RETRYABLE = {429, 500, 502, 503, 504}

# Hand-checked sample: one lag-1 notice, one re-created notice, the 2020-DON286 pair,
# the Ebola DRC PHEIC declaration, and the 5 September 2025 briefing (mpox 2024 end).
EBOLA_PHEIC = ("ebola-outbreak-in-the-democratic-republic-of-the-congo-declared-a-public-health-"
               "emergency-of-international-concern")
BRIEFING_2025_09_05 = "who-director-general-s-opening-remarks-at-the-media-briefing---5-september-2025"
SAMPLE: dict[str, Any] = {
    "start_day": "2019-07-17",
    "end_day": "2026-05-16",
    "don_url_names": [
        "2026-DON602", "2024-DON514", "2020-DON286", "influenza-a(h1n2)-variant-virus-brazil",
    ],
    "news_url_names": [EBOLA_PHEIC],
    "speech_url_names": [BRIEFING_2025_09_05],
    "pheic_url_names": [EBOLA_PHEIC, BRIEFING_2025_09_05],
}


def listing_url(route: str, selection: Mapping[str, Any], skip: int) -> str:
    """One listing page for ``route``, display days inclusive, optional UrlName filter."""
    checked = _checked(selection)
    endpoint, fields, names_key = ROUTES[route]
    parts = [
        f"PublicationDateAndTime ge {checked['start_day']}T00:00:00Z",
        f"PublicationDateAndTime le {checked['end_day']}T23:59:59Z",
    ]
    names = checked.get(names_key)
    if names:
        parts.append("(" + " or ".join(f"UrlName eq '{name}'" for name in names) + ")")
    query = urlencode({
        "$select": fields,
        "$filter": " and ".join(parts),
        "$orderby": "PublicationDateAndTime",
        "$top": str(checked["page_size"]),
        "$skip": str(skip),
    })
    return f"{endpoint}?{query}"


def cdx_url(page: str) -> str:
    """The earliest HTTP 200 capture of ``page`` in the Wayback CDX API."""
    return "https://web.archive.org/cdx/search/cdx?" + urlencode({
        "url": page, "output": "json", "fl": "timestamp,statuscode",
        "filter": "statuscode:200", "limit": "1",
    })


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save the listing pages and CDX rows ``selection`` names, and write ``selection.json``.

    An existing capture is reused, so a run that Wayback refused can be started again. A refused
    lookup is retried with a doubling wait. News and speeches are fetched only when their
    UrlName list is present.
    """
    checked = _checked(selection)
    headers = contact_headers(contact_email)
    root = Path(raw_root)
    captures: list[dict[str, str]] = []
    pages: list[tuple[str, dict[str, Any]]] = []
    for route, (_, _, names_key) in ROUTES.items():
        if route != "don" and names_key not in checked:
            continue
        for filename, items in _pages(root, route, checked, headers):
            captures.append({"route": route, "filename": filename})
            pages.extend((route, item) for item in items)
    for route, item in pages:
        name = item["UrlName"]
        filename = f"cdx/{name}.json"
        _cdx(root, filename, page_url(route, item), headers)
        captures.append({"route": "cdx", "filename": filename, "url_name": name})
    written = {**checked, "captures": captures}
    write_selection(root, written)
    return written


def _pages(root: Path, route: str, selection: Mapping[str, Any],
           headers: dict[str, str]) -> list[tuple[str, list[dict[str, Any]]]]:
    saved: list[tuple[str, list[dict[str, Any]]]] = []
    skip = 0
    while len(saved) < _MAX_PAGES:
        filename = f"{route}/page-{skip}.json"
        artifact = _capture(root, filename, listing_url(route, selection, skip), headers, _PAUSE)
        items = json.loads(artifact.path.read_bytes())["value"]
        if not isinstance(items, list):
            raise TypeError(f"{filename} has no value list")
        saved.append((filename, items))
        if len(items) < int(selection["page_size"]):
            return saved
        skip += int(selection["page_size"])
    raise RuntimeError(f"{route} listing did not end within {_MAX_PAGES} pages")


def _cdx(root: Path, filename: str, page: str, headers: dict[str, str]) -> None:
    path = root / filename
    if path.exists():
        return
    url = cdx_url(page)
    last: Exception | None = None
    for attempt in range(_ATTEMPTS):
        try:
            body = _get(url, headers)
            rows = json.loads(body)
            if not isinstance(rows, list):
                raise TypeError("CDX listing is not a list")
            if len(rows) <= 1 and attempt + 1 < _ATTEMPTS:
                time.sleep(min(60.0, _CDX_PAUSE * 2**attempt))
                continue
            record_capture(root, filename, url, body, captured_at=datetime.now(UTC),
                           content_type="application/json")
            time.sleep(_CDX_PAUSE)
            return
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError, TypeError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in _RETRYABLE:
                raise
            last = exc
            time.sleep(min(60.0, _CDX_PAUSE * 2**attempt))
    assert last is not None
    raise last


def _capture(root: Path, filename: str, url: str, headers: dict[str, str], pause: float):
    if (root / filename).exists():
        return capture_url(root, filename, url, headers=headers)
    last: Exception | None = None
    for attempt in range(_ATTEMPTS):
        try:
            artifact = capture_url(root, filename, url, headers=headers)
            time.sleep(pause)
            return artifact
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in _RETRYABLE:
                raise
            last = exc
            time.sleep(min(60.0, pause * 2**attempt))
    assert last is not None
    raise last


def _get(url: str, headers: dict[str, str]) -> bytes:
    request_headers = {"User-Agent": "WorldReset-research/0.1 (source archive capture)", "Accept": "application/json"}
    request_headers.update(headers)
    with httpx.Client(timeout=60.0, follow_redirects=True, headers=request_headers) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.content


def _checked(selection: Mapping[str, Any]) -> dict[str, Any]:
    start = _day(selection.get("start_day"), "start_day")
    end = _day(selection.get("end_day"), "end_day")
    if start > end:
        raise ValueError("start_day is after end_day")
    page_size = int(selection.get("page_size", PAGE_SIZE))
    if not 1 <= page_size <= PAGE_SIZE:
        raise ValueError(f"page_size must be from 1 to {PAGE_SIZE}")
    checked: dict[str, Any] = {
        "start_day": start.isoformat(), "end_day": end.isoformat(), "page_size": page_size,
    }
    for key in ("don_url_names", "news_url_names", "speech_url_names", "pheic_url_names"):
        if key not in selection:
            continue
        names = selection[key]
        if not isinstance(names, list) or not names:
            raise ValueError(f"{key} must be a non-empty list when set")
        clean = []
        for name in names:
            if not isinstance(name, str) or _URL_NAME.fullmatch(name) is None:
                raise ValueError(f"url name {name!r} is not a WHO UrlName")
            clean.append(name)
        checked[key] = clean
    return checked


def _day(value: object, key: str) -> date:
    if not isinstance(value, str) or _DAY.fullmatch(value) is None:
        raise ValueError(f"{key} must be YYYY-MM-DD")
    return date.fromisoformat(value)
