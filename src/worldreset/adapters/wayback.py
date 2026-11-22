"""Find, capture and read the Wayback Machine's copies of a URL: one module for every Source.

The Archive's CDX API lists its captures of a URL (``CdxRow``: when, which URL, the digest of the
bytes it stored, the HTTP status). A Source that reads copies works in four steps:

1. list the captures: ``capture_listing`` saves the listing as a Raw capture and ``read_listing``
   reads it back; the listing is the evidence of which copy the Archive held when
   (``list_captures`` asks without saving);
2. pick from the rows in code (``first_of_each_content``, ``last_of_each_day``); never type a
   capture time by hand;
3. capture each pick with ``capture_copy``, passing the row's digest and, for a file the crawler
   may have cut, a completeness check;
4. in the Adapter, date a copy by ``copy_time`` of its Raw capture's ``url`` (the capture the
   Archive served, never the time asked for) and read it with ``read_copy`` and
   ``origin_last_modified``.

What the Archive does that this module answers (each of these opened Records early or kept wrong
bytes in a Source reviewed on 2026-11-13):

- It answers some requests for one capture with a redirect to another one, hours or days away,
  later or earlier.
  A copy is saved under the timestamp it was served from, and its sidecar ``url`` names that
  capture.
- It stores many responses gzip-encoded, and the CDX digest is the SHA-1 of the bytes as stored.
  A copy is asked for with ``Accept-Encoding: identity`` and kept exactly as sent (httpx's
  ``iter_raw``; ``iter_bytes`` would decode it), so it hashes to its digest; ``read_copy`` decodes.
- Its crawler cut some bodies (at 1 MiB), and the stored record and its digest are of the cut
  bytes: only a check of the body itself (``complete``) tells.

Pace: the Archive refuses connections for a while from a client that asks too fast (more than
about 15 requests a minute), and it counts all processes on one machine as one client: on
2026-11-13 twelve acquisitions running side by side made it refuse us for hours. So every request,
from any process on the machine, waits until ``PAUSE_SECONDS`` have passed since the last one
(``PACE_FILE`` holds that time), and a refused or failed request is retried after each wait in
``RETRY_WAITS``. web.archive.org also refuses some cloud hosts outright: run acquisitions where it
answers.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import tempfile
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import NamedTuple, TypeVar

import httpx

from worldreset.adapters.capture import CapturedArtifact, capture_url, load_capture, record_capture
from worldreset.core.models import require_utc

CDX = "https://web.archive.org/cdx/search/cdx"
LISTING_FIELDS = ["timestamp", "original", "digest", "statuscode", "length"]
PAUSE_SECONDS = 5.0
RETRY_WAITS = (30.0, 60.0, 120.0, 300.0, 600.0)
CUT_OFF_TRIES = 3
PACE_FILE = Path(tempfile.gettempdir()) / "worldreset-wayback-pace"
_COPY_URL = re.compile(r"https://web\.archive\.org/web/(\d{14})id_/")
# The response headers saved with a copy, besides the origin's (x-archive-*): see capture_copy.
_CAPTURE_HEADERS = frozenset({"content-type", "content-encoding", "content-length", "memento-datetime"})
_USER_AGENT = {"User-Agent": "WorldReset-research/0.1 (source archive capture)"}
T = TypeVar("T")


class CdxRow(NamedTuple):
    """One capture in a CDX listing, in the API's own strings.

    ``statuscode`` is the HTTP status the crawler got, or "-" for a revisit: the crawler fetched
    the URL again and found the same bytes as the earlier capture with this ``digest``.
    ``original`` is the URL captured, the one to fetch the row's copy by (in a prefix listing each
    row has its own). Listings saved before 2026-11-13 (EIA's) did not ask for ``original`` and
    ``length``; there they are None.
    """

    timestamp: str          # YYYYMMDDhhmmss, UTC
    original: str | None
    digest: str             # base32 SHA-1 of the bytes as stored
    statuscode: str
    length: str | None      # the size of the stored (compressed) record, not of the body

    @property
    def time(self) -> datetime:
        return _stamp_time(self.timestamp)


def list_captures(url: str, *, start: str, end: str, prefix: bool = False) -> list[CdxRow]:
    """Every capture of ``url`` from day ``start`` through day ``end`` (``YYYYMMDD``), in time
    order, revisits and failed captures included.

    With ``prefix`` the rows are those of every URL that starts with ``url`` (a file also captured
    as ``<url>?la=en``), each with its own ``original``. A document that moved between URLs is
    listed once per URL and the rows merged by time.
    """
    def fetch() -> str:
        response = httpx.get(_listing_url(url, start, end, prefix), headers=_USER_AGENT, timeout=120.0)
        response.raise_for_status()
        return response.text

    return _rows(politely(fetch))


def capture_listing(raw_root: Path, url: str, filename: str, *, start: str, end: str,
                    prefix: bool = False) -> str:
    """Save the listing ``list_captures`` reads as the Raw capture ``filename`` (reused unfetched
    when already saved) and return ``filename``."""
    if not (Path(raw_root) / filename).exists():
        politely(lambda: capture_url(raw_root, filename, _listing_url(url, start, end, prefix),
                                     timeout=120.0))
    return filename


def read_listing(path: Path) -> list[CdxRow]:
    """The rows of a listing ``capture_listing`` saved, in time order."""
    return _rows(path.read_text())


def first_of_each_content(rows: Iterable[CdxRow]) -> list[CdxRow]:
    """The successful captures (status 200) that start a run of equal content (one digest): one
    copy for each change of the file. A revisit or failed capture inside a run does not end it.

    ``rows`` in time order, as a listing gives them. A prefix listing that holds several different
    documents is picked one document at a time.
    """
    picked: list[CdxRow] = []
    for row in rows:
        if row.statuscode == "200" and (not picked or picked[-1].digest != row.digest):
            picked.append(row)
    return picked


def last_of_each_day(rows: Iterable[CdxRow]) -> list[CdxRow]:
    """The last successful capture (status 200) of each UTC day: the page as it stood nearest the
    day's end that the Archive saw. ``rows`` in time order, as a listing gives them."""
    days = {row.timestamp[:8]: row for row in rows if row.statuscode == "200"}
    return list(days.values())


def copy_url(timestamp: str, url: str) -> str:
    """The URL of the Archive's copy of ``url`` at ``timestamp``, as captured (``id_``: without
    the Archive's banner or rewritten links)."""
    return f"https://web.archive.org/web/{timestamp}id_/{url}"


def copy_time(url: str) -> datetime:
    """The capture time of the copy at ``url`` (a ``copy_url``). Read it from a Raw capture's
    ``url``, the copy the Archive served, never from the timestamp asked for."""
    match = _COPY_URL.match(url)
    if match is None:
        raise ValueError(f"not a Wayback copy URL: {url}")
    return _stamp_time(match[1])


def capture_copy(raw_root: Path, url: str, timestamp: str, name: str, *,
                 digest: str | None = None,
                 complete: Callable[[bytes], bool] | None = None) -> CapturedArtifact | None:
    """Save the Archive's copy of ``url`` at ``timestamp`` as ``wayback/<served>/<name>``, the
    headers that describe it beside it as the Raw capture ``<name>.headers.json`` (the body's
    encoding, the capture time, and the origin's own headers as ``x-archive-orig-*``), and return
    the copy.

    ``<served>`` is the timestamp of the capture the Archive actually sent, which a redirect makes
    another than ``timestamp``, later or earlier (a request for 20251105115012 of a Rotten Tomatoes
    page gets 20251107090918's bytes; one for 20170315014559 of an SEC page gets 20170303011756's). The copy's ``url`` names that capture, and ``copy_time`` of it is the
    one time to date the bytes by; its ``requested_url`` is the request that fetched it.

    Returns None and saves nothing when the Archive no longer serves the copy (a 4xx other than
    429) or keeps cutting it off midway; when it is sent in an encoding this module cannot read
    (brotli); when the bytes do not hash to ``digest`` (the listing
    row's: the transfer was cut, or a redirect sent other content); or when the decoded body fails
    ``complete`` ("this xlsx opens", "this PDF parses to its last page", "this TSV ends with a
    newline": the crawler cut some bodies, and their digest is of the cut bytes). A 429 or 5xx
    that outlasts every retry raises: skipping it would quietly drop evidence.

    A copy already saved is reused unfetched, so a stopped run can be rerun; only a request the
    Archive redirected is sent again, since its copy is saved under the served time.
    """
    root = Path(raw_root)
    filename = f"wayback/{timestamp}/{name}"
    # The headers are written after the copy, so they mark a copy saved whole.
    if (root / _headers_file(filename)).exists():
        return load_capture(root, filename)
    requested = copy_url(timestamp, url)

    def fetch() -> tuple[bytes, httpx.Headers, str]:
        with (httpx.Client(timeout=120.0, follow_redirects=True,
                           headers={**_USER_AGENT, "Accept-Encoding": "identity"}) as client,
              client.stream("GET", requested) as response):
            response.raise_for_status()
            return b"".join(response.iter_raw()), response.headers, str(response.url)

    try:
        body, headers, served_url = politely(fetch)
    except httpx.RemoteProtocolError:           # cut off midway on every try
        return None
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 429 or error.response.status_code >= 500:
            raise
        return None
    if digest is not None and base64.b32encode(hashlib.sha1(body).digest()).decode() != digest:
        return None
    # A copy in an encoding this module cannot read (a brotli body, rare: 0 of 10 sampled kworb
    # copies of 2022-2026) is skipped like a cut one, so the caller tries another capture; saved,
    # it would stop every later read of the copy.
    if headers.get("content-encoding") not in READABLE_ENCODINGS:
        return None
    if complete is not None:
        try:
            decoded = _decoded(body, headers.get("content-encoding"))
        except EOFError:                        # a gzip body the crawler cut does not even decode
            return None
        if not complete(decoded):
            return None
    filename = f"wayback/{copy_time(served_url):%Y%m%d%H%M%S}/{name}"
    if (root / _headers_file(filename)).exists():     # an earlier request was sent this capture
        return load_capture(root, filename)
    now = datetime.now(UTC)
    saved = record_capture(root, filename, requested, body, captured_at=now,
                           content_type=headers.get("content-type"), final_url=served_url)
    # Only what describes the capture is kept: how the body is encoded, when the Archive took
    # it, and the origin's own headers at that time (x-archive-orig-*). Everything else is about
    # the request that fetched it (the Archive's server, a cookie, timings) and some of it names
    # the network the request came from (x-nid, x-as), which must not travel with a sample.
    kept = {name: value for name, value in headers.items()
            if name in _CAPTURE_HEADERS or name.startswith("x-archive-")}
    record_capture(root, _headers_file(filename), requested,
                   json.dumps(kept, indent=1, sort_keys=True).encode() + b"\n",
                   captured_at=now, content_type="application/json", final_url=served_url)
    return saved


def read_copy(load: Callable[[str], CapturedArtifact], filename: str) -> bytes:
    """The body of the copy ``capture_copy`` saved as ``filename``, decoded as its saved headers
    say: gunzipped when the Archive sent it gzip-encoded, as sent when they name no encoding; any
    other encoding raises ValueError.

    ``load`` reads a Raw capture by filename. In an Adapter pass ``recorder.load``, so that the
    copy and its headers are both listed in the Adapter-run Manifest; elsewhere
    ``functools.partial(load_capture, raw_root)``.
    """
    body = load(filename).path.read_bytes()
    return _decoded(body, _saved_headers(load, filename).get("content-encoding"))


def origin_last_modified(load: Callable[[str], CapturedArtifact], filename: str) -> datetime | None:
    """The Last-Modified the origin sent when the Archive captured the copy saved as ``filename``
    (``x-archive-orig-last-modified`` in its saved headers), or None when it sent none. ``load``
    as in ``read_copy``."""
    value = _saved_headers(load, filename).get("x-archive-orig-last-modified")
    if value is None:
        return None
    return require_utc(parsedate_to_datetime(value), "x-archive-orig-last-modified")


def politely(call: Callable[[], T]) -> T:
    """Run one request to the Archive in this machine's turn (see the module docstring), and again
    after each wait in ``RETRY_WAITS`` while the Archive refuses the connection, times out,
    rate-limits (429) or fails (5xx). A response cut off midway is tried ``CUT_OFF_TRIES`` times in
    all; a 4xx other than 429 is not retried. A request that still fails raises."""
    cut_off = 0
    for wait in (*RETRY_WAITS, None):
        _take_turn()
        try:
            return call()
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
            cut_off += isinstance(error, httpx.RemoteProtocolError)
            if (wait is None or cut_off >= CUT_OFF_TRIES
                    or (status is not None and status != 429 and status < 500)):
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def _take_turn() -> None:
    """Wait until ``PAUSE_SECONDS`` have passed since the last request any process on this machine
    sent the Archive, then write this request's time. Waiting processes hold the lock one at a
    time, so each finds the time its predecessor wrote."""
    import fcntl  # POSIX only; imported here so reading copies needs no fcntl

    with PACE_FILE.open("a+") as pace:
        fcntl.flock(pace, fcntl.LOCK_EX)        # released when the file closes
        pace.seek(0)
        last = float(pace.read() or 0)          # empty: no request yet
        time.sleep(max(0.0, last + PAUSE_SECONDS - time.time()))
        pace.truncate(0)
        pace.write(str(time.time()))


def _listing_url(url: str, start: str, end: str, prefix: bool) -> str:
    """The CDX request for every capture of ``url``: no status filter and no collapsing, so
    revisits and failed captures are listed too."""
    return str(httpx.URL(CDX, params={"url": url, "output": "json", "from": start, "to": end,
                                      "matchType": "prefix" if prefix else "exact",
                                      "fl": ",".join(LISTING_FIELDS)}))


def _rows(text: str) -> list[CdxRow]:
    """A CDX JSON listing's rows, by the field names of its header row, in time order (a prefix
    listing comes ordered by URL first)."""
    rows = json.loads(text or "[]")             # the CDX API answers an empty body when nothing matches
    named = [dict(zip(rows[0], row, strict=True)) for row in rows[1:]]
    # The API repeats rows (one capture came back three times in a 2026 listing), and a repeated
    # row would start a "run of equal content" of its own: each row is kept once. Rows of the same
    # second (two URLs of a prefix listing) are ordered by their other fields, so that a rerun
    # picks the same copies.
    kept = {CdxRow(row["timestamp"], row.get("original"), row["digest"], row["statuscode"],
                   row.get("length")) for row in named}
    return sorted(kept, key=lambda row: (row.timestamp, row.original or "", row.digest, row.statuscode))


GZIP_MAGIC = b"\x1f\x8b"
READABLE_ENCODINGS = (None, "identity", "gzip")


def _stamp_time(timestamp: str) -> datetime:
    return datetime.strptime(timestamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC)


def _headers_file(filename: str) -> str:
    return f"{filename}.headers.json"


def _saved_headers(load: Callable[[str], CapturedArtifact], filename: str) -> dict[str, str]:
    return json.loads(load(_headers_file(filename)).path.read_text())


def _decoded(body: bytes, encoding: str | None) -> bytes:
    if encoding in (None, "identity"):
        return body
    if encoding == "gzip":
        # The Archive replays some captures with the origin's "Content-Encoding: gzip" over a body
        # it stored decoded (kworb and TSA pages, 2022-2025): the bytes decide, not the label. A
        # body that is neither gzip nor a whole page fails the copy's ``complete`` check or its
        # reader, as any other unreadable copy does.
        return gzip.decompress(body) if body[:2] == GZIP_MAGIC else body
    raise ValueError(f"copy sent with Content-Encoding {encoding!r}")
