"""Capture SEC fails-to-deliver Raw captures for a selection and write its selection.json.

From sec.gov (contact-bearing User-Agent, at most 10 requests a second): today's listing page,
each selected file at the href the listing gives, the response headers of each request, and for
the 2017-01..03 files the headers of their older ``foia/failsreports`` URL.

From web.archive.org (run where it answers; it refuses some cloud hosts): every Wayback copy of
the listing page in the selection's time range and every copy of each file, at each URL the file
has had. Copies are fetched with ``Accept-Encoding: identity`` and saved raw (``iter_raw``), with
their response headers, whose ``x-archive-orig-last-modified`` is the original Last-Modified; the
Adapter gunzips only when parsing and refuses a copy that does not parse to its end.

    uv run python scripts/acquire-samples.py --source sec-ftd-closes --raw-root samples \\
        --contact-email you@ucsd.edu
    uv run python scripts/run-adapter.py --source sec-ftd-closes --raw-root samples/sec-ftd-closes
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import httpx

from worldreset.adapters.capture import contact_headers, record_capture, write_selection
from worldreset.adapters.sec_ftd_closes.adapter import (
    FOIA_HALVES,
    FOIA_URL,
    LISTING_URL,
    half_end,
    listing_halves,
    selected_halves,
)

SEC = "https://www.sec.gov"
# The page's earlier address; CDX is asked for both.
LISTING_URLS = (LISTING_URL, "https://www.sec.gov/data/foiadocsfailsdatahtm")
CDX = "https://web.archive.org/cdx/search/cdx"
# Earlier URLs of files the listing now links elsewhere (Xinyue's review, 2026-11-10).
EARLIER_URLS = {
    "202308b": ["https://www.sec.gov/files/data/fails-deliver-data/cnsfails202308b.zip"],
    "202601a": ["https://www.sec.gov/files/data/other/fails-deliver-data/cnsfails202601a.zip"],
}
SEC_PAUSE = 0.15                 # under 10 requests a second
WAYBACK_PAUSE = 5.0              # the Archive refuses clients faster than about 15 a minute
RETRY_WAITS = (30.0, 60.0, 120.0, 300.0)
LISTING_DAYS_AFTER = 120         # listing copies looked at after a half-month's end
T = TypeVar("T")

# The sample in samples/sec-ftd-closes/: 2019-10 first half (cnsfails201910a_0.zip, 0.8 MB),
# re-stamped 2020-12-19, so its time comes from the Wayback copy's original Last-Modified; and
# one listing copy that links it.
SAMPLE: dict[str, Any] = {"start_half": "201910a", "end_half": "201910a",
                          "listing_copies": 1, "copies_per_file": 1}


def _fetch(client: httpx.Client, url: str, *, pause: float) -> tuple[bytes, dict[str, str], str]:
    """GET one URL; the body exactly as sent (no content decoding), the headers, the final URL."""
    def call() -> tuple[bytes, dict[str, str], str]:
        with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
            response.raise_for_status()
            body = b"".join(response.iter_raw())
            return body, dict(response.headers), str(response.url)
    return _politely(call, pause)


def _politely(call: Callable[[], T], pause: float) -> T:
    for wait in (*RETRY_WAITS, None):
        time.sleep(pause)
        try:
            return call()
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
            if wait is None or (status is not None and status != 429 and status < 500):
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def _save(raw_root: Path, filename: str, url: str, body: bytes, headers: Mapping[str, str],
          final_url: str) -> None:
    now = datetime.now(UTC)
    record_capture(raw_root, filename, url, body, captured_at=now,
                   content_type=headers.get("content-type"), final_url=final_url)
    record_capture(raw_root, f"{filename}.headers.json", url,
                   (json.dumps(dict(headers), indent=1, sort_keys=True) + "\n").encode(),
                   captured_at=now, content_type="application/json", final_url=final_url)


def _cdx(client: httpx.Client, url: str, start: str, end: str) -> list[str]:
    params = {"url": url, "output": "json", "from": start, "to": end,
              "filter": "statuscode:200", "collapse": "digest", "fl": "timestamp"}

    def call() -> list[str]:
        response = client.get(CDX, params=params)
        response.raise_for_status()
        return [row[0] for row in json.loads(response.text or "[]")[1:]]
    return _politely(call, WAYBACK_PAUSE)


def _wayback(client: httpx.Client, raw_root: Path, filename: str, stamp: str, url: str) -> None:
    if (Path(raw_root) / filename).exists():
        return
    try:
        body, headers, final = _fetch(client, f"https://web.archive.org/web/{stamp}id_/{url}",
                                      pause=WAYBACK_PAUSE)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 429 or error.response.status_code >= 500:
            raise
        return                                    # listed but no longer served
    _save(raw_root, filename, url, body, headers, final)


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture what the selection names, then write selection.json. ``listing_copies`` and
    ``copies_per_file`` (optional) cap how many Wayback copies are kept, earliest first."""
    selection = dict(selection)
    halves = selected_halves(selection)
    raw_root = Path(raw_root)
    sec = httpx.Client(timeout=120.0, follow_redirects=True, headers=contact_headers(contact_email))
    archive = httpx.Client(timeout=180.0, follow_redirects=True, headers=contact_headers(contact_email))
    with sec, archive:
        if not (raw_root / "listing/live.html").exists():
            _save(raw_root, "listing/live.html", LISTING_URL,
                  *_fetch(sec, LISTING_URL, pause=SEC_PAUSE))
        linked = listing_halves((raw_root / "listing/live.html").read_bytes())
        for half in halves:
            href = linked.get(half)
            if href is None:
                continue                          # the Adapter emits the Gap
            url = href if href.startswith("http") else SEC + href
            name = url.rsplit("/", 1)[-1]
            if not (raw_root / f"zips/{name}").exists():
                _save(raw_root, f"zips/{name}", url, *_fetch(sec, url, pause=SEC_PAUSE))
            if half in FOIA_HALVES and not (raw_root / f"foia/cnsfails{half}.zip").exists():
                foia = FOIA_URL.format(half=half)
                _save(raw_root, f"foia/cnsfails{half}.zip", foia, *_fetch(sec, foia, pause=SEC_PAUSE))
            start = half_end(half).strftime("%Y%m%d")
            kept = 0
            for copy_of in [url, *EARLIER_URLS.get(half, [])]:
                for stamp in _cdx(archive, copy_of, start, datetime.now(UTC).strftime("%Y%m%d")):
                    if kept >= selection.get("copies_per_file", 10**6):
                        break
                    _wayback(archive, raw_root, f"wayback/{stamp}/{copy_of.rsplit('/', 1)[-1]}",
                             stamp, copy_of)
                    kept += 1
        first, last = half_end(halves[0]), half_end(halves[-1]) + timedelta(LISTING_DAYS_AFTER)
        pages = {stamp: page for page in reversed(LISTING_URLS)
                 for stamp in _cdx(archive, page, first.strftime("%Y%m%d"), last.strftime("%Y%m%d"))}
        stamps = sorted(pages)
        cap = selection.get("listing_copies")
        if cap is not None:                       # a small sample: the latest copies in range
            stamps = stamps[-cap:] if cap else []
        for stamp in stamps:
            _wayback(archive, raw_root, f"listing/wayback/{stamp}.html", stamp, pages[stamp])
    write_selection(raw_root, {key: selection[key] for key in ("start_half", "end_half")})
    return dict(selection)

