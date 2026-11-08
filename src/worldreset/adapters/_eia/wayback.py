"""Find and capture the Wayback Machine's copies of an EIA URL (for release-day evidence).

The CDX API lists the captures of a URL; each copy is fetched unmodified with the ``id_`` flag
and saved as ``wayback/<timestamp>/<name>``. web.archive.org refuses connections from some cloud
hosts: run the backfill where it answers. Save copies only through these functions: an Adapter
reads a copy's URL and digest from its ``.capture.json``, so a file saved by hand is a Gap.

``capture_listing`` keeps the CDX listing itself, revisits included, as a Raw capture: a revisit is
the Archive fetching the URL again and finding the same bytes, so it shows which file EIA still
served at that moment, which the copies alone (one per run of equal content) cannot show.

The Archive also refuses connections for a while from a client that asks too fast (about 15
requests a minute), so every request waits ``PAUSE_SECONDS`` and a refused or failed one is retried
with growing waits. A copy the Archive keeps cutting off midway is skipped after a few tries, like
a copy it no longer serves (a 4xx). A copy still refused once every wait is spent (429 or 5xx)
stops the run instead: skipping it would quietly drop evidence a release day rests on. A copy
already saved is reused unfetched, so a run that stops can be rerun, and a rerun tries the skipped
copies again.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

import httpx

from worldreset.adapters.capture import capture_url

CDX = "https://web.archive.org/cdx/search/cdx"
COPY_URL = re.compile(r"https://web\.archive\.org/web/(\d{14})id_/")
LISTING_FIELDS = ["timestamp", "digest", "statuscode"]
PAUSE_SECONDS = 5.0
RETRY_WAITS = (30.0, 60.0, 120.0, 300.0, 600.0)
CUT_OFF_TRIES = 3
T = TypeVar("T")


def _politely(call: Callable[[], T], *, sleep: Callable[[float], None] = time.sleep) -> T:
    """Run one request after the pause; retry it after each wait in ``RETRY_WAITS`` when the
    Archive refuses the connection, times out, rate-limits (429) or fails (5xx); a response cut
    off midway is tried ``CUT_OFF_TRIES`` times in all."""
    cut_off = 0
    for wait in (*RETRY_WAITS, None):
        sleep(PAUSE_SECONDS)
        try:
            return call()
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
            cut_off += isinstance(error, httpx.RemoteProtocolError)
            if (wait is None or cut_off >= CUT_OFF_TRIES
                    or (status is not None and status != 429 and status < 500)):
                raise
            sleep(wait)
    raise AssertionError("unreachable")


def copy_url(timestamp: str, url: str) -> str:
    return f"https://web.archive.org/web/{timestamp}id_/{url}"


def list_copies(url: str, *, start: str, end: str, headers: Mapping[str, str] | None = None,
                collapse: str = "digest") -> list[str]:
    """Timestamps (``YYYYMMDDhhmmss``) of the successful captures of ``url`` between ``start`` and
    ``end`` (``YYYYMMDD``): one per run of equal content (``collapse="digest"``), or one per day
    (``collapse="timestamp:8"``)."""
    params = {"url": url, "output": "json", "from": start, "to": end,
              "filter": "statuscode:200", "collapse": collapse, "fl": "timestamp"}

    def fetch() -> httpx.Response:
        response = httpx.get(CDX, params=params, headers=dict(headers or {}), timeout=60.0)
        response.raise_for_status()
        return response

    rows = json.loads(_politely(fetch).text or "[]")
    return [row[0] for row in rows[1:]]


def capture_copy(raw_root: Path, url: str, timestamp: str, name: str,
                 headers: Mapping[str, str] | None = None) -> str | None:
    """Save one copy as ``wayback/<timestamp>/<name>`` (reused when already saved); None when the
    Archive lists it but no longer serves it (a 4xx other than 429), or keeps cutting it off. A
    429 or 5xx that outlasts every retry raises."""
    filename = f"wayback/{timestamp}/{name}"
    if not (Path(raw_root) / filename).exists():
        try:
            _politely(lambda: capture_url(raw_root, filename, copy_url(timestamp, url), headers=headers,
                                          timeout=120.0))
        except httpx.RemoteProtocolError:
            return None
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 429 or error.response.status_code >= 500:
                raise
            return None
    return filename


def capture_copies(raw_root: Path, url: str, name: str, *, start: str, end: str,
                   headers: Mapping[str, str] | None = None) -> list[str]:
    """Capture every copy and return the filenames saved under ``raw_root``."""
    saved = (capture_copy(raw_root, url, timestamp, name, headers)
             for timestamp in list_copies(url, start=start, end=end, headers=headers))
    return [filename for filename in saved if filename]


def copy_time(url: str) -> datetime:
    """The Archive's time of the copy at ``url`` (a ``copy_url``). Read it from the URL the copy was
    finally fetched from (the capture's ``url``): the Archive answers some requests with a redirect
    to another capture (``20170111231812`` of pswrgvwall.xls serves ``20170118234023``'s bytes)."""
    match = COPY_URL.match(url)
    if match is None:
        raise ValueError(f"not a Wayback copy URL: {url}")
    return datetime.strptime(match[1], "%Y%m%d%H%M%S").replace(tzinfo=UTC)


def listing_url(url: str, *, start: str, end: str) -> str:
    """The CDX request for every capture of ``url`` between ``start`` and ``end`` (``YYYYMMDD``):
    no status filter and no collapsing, so revisits and failed captures are listed too."""
    return str(httpx.URL(CDX, params={"url": url, "output": "json", "from": start, "to": end,
                                      "fl": ",".join(LISTING_FIELDS)}))


def capture_listing(raw_root: Path, url: str, filename: str, *, start: str, end: str,
                    headers: Mapping[str, str] | None = None) -> str:
    """Save the CDX listing of ``listing_url`` as the Raw capture ``filename`` (reused when saved)."""
    if not (Path(raw_root) / filename).exists():
        _politely(lambda: capture_url(raw_root, filename, listing_url(url, start=start, end=end),
                                      headers=headers, timeout=120.0))
    return filename


def read_listing(path: Path) -> list[tuple[datetime, str, str]]:
    """A saved listing's captures as (time, digest, status), in time order. The status is the
    HTTP status of a capture, or "-" for a revisit (the same bytes as the earlier capture with
    that digest). Raises ValueError when the file is not such a listing."""
    rows = json.loads(path.read_text() or "[]")
    if rows and rows[0] != LISTING_FIELDS:
        raise ValueError(f"listing fields are {rows[0]}, not {LISTING_FIELDS}")
    return sorted((datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC), digest, status)
                  for stamp, digest, status in rows[1:])
