"""Capture SEC fails-to-deliver Raw captures for a selection and write its selection.json.

From web.archive.org, through ``worldreset.adapters.wayback`` (its pace, its plain User-Agent):

- the CDX listing of each of the listing page's four URLs since 2016-12, saved, and the first
  copy of each content captured from the first half's end to ``LISTING_DAYS_AFTER`` days after
  the last half's end;
- for each file, the CDX listing of every URL it has had (the listed one, ``EARLIER_URLS`` and,
  for 2017-01..03, ``FOIA_URL``) from its half's end to today, saved, and its copies earliest
  first, up to the first whole copy with the same text as the file read: the copy that carries
  the original Last-Modified. Copies with other text (202204a's first posting) are kept too.

From sec.gov, only when a contact address is given (SEC asks automated clients for one and at
most 10 requests a second): today's listing page, and each selected file at the href it gives,
with its response headers. Without one, the Archive stands in for sec.gov: the hrefs come from
the newest listing copy, and the newest copy of each file is the file read.

A backfill keeps every Record of a run in memory, so run it one year per selection (12.5 M
Records in 2017-01..2026-08). The listing range of a year's selection reaches every first link
measured (the latest is 2020-09-03, for 202004a/b).

    uv run python scripts/acquire-samples.py --source sec-ftd-closes --raw-root samples
    uv run python scripts/run-adapter.py --source sec-ftd-closes --raw-root samples/sec-ftd-closes
"""

from __future__ import annotations

import json
import time
import zipfile
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from worldreset.adapters.capture import (
    CapturedArtifact,
    capture_url,
    contact_headers,
    load_capture,
    record_capture,
    write_selection,
)
from worldreset.adapters.sec_ftd_closes.adapter import (
    LISTING_URL,
    LISTING_URLS,
    half_end,
    listing_halves,
    page_name,
    parses_to_end,
    read_file,
    selected_halves,
)
from worldreset.adapters.wayback import (
    CdxRow,
    capture_copy,
    capture_listing,
    copy_time,
    first_of_each_content,
    list_captures,
    read_copy,
    read_listing,
)

SEC = "https://www.sec.gov"
# Earlier URLs of files the listing now links elsewhere (plan review, 2026-11-10).
EARLIER_URLS = {
    "202308b": ["https://www.sec.gov/files/data/fails-deliver-data/cnsfails202308b.zip"],
    "202601a": ["https://www.sec.gov/files/data/other/fails-deliver-data/cnsfails202601a.zip"],
}
# The 2017-01..03 files' first URL. Their listed URL's copies carry a 2017-05-05 folder move as
# Last-Modified; the copies here carry the original one.
FOIA_URL = "https://www.sec.gov/foia/failsreports/cnsfails{half}.zip"
FOIA_HALVES = frozenset(f"20170{m}{h}" for m in (1, 2, 3) for h in "ab")
SEC_PAUSE = 0.15                 # under 10 requests a second
LISTING_DAYS_AFTER = 120         # listing captures read after the last half-month's end
LISTING_HISTORY_START = "20161201"

# The sample in samples/sec-ftd-closes/: 2019-10's first half (0.8 MB), re-stamped by SEC on
# 2020-12-19, so it opens at the original Last-Modified its Wayback copy carries.
SAMPLE: dict[str, Any] = {"start_half": "201910a", "end_half": "201910a"}


def acquire(raw_root: Path, selection: dict[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture what the selection names (``start_half``..``end_half``), then write
    selection.json with the saved listing-page CDX listings the Adapter reads."""
    raw_root = Path(raw_root)
    halves = selected_halves(selection)
    first, last = half_end(halves[0]), half_end(halves[-1]) + timedelta(LISTING_DAYS_AFTER)
    listings, pages, today = [], [], datetime.now(UTC)
    for url in LISTING_URLS:
        # The whole history is listed, so that every revisit's digest finds its capture (a
        # revisit of a redirect is not the page); copies are fetched for the range only.
        listings.append(capture_listing(raw_root, url, f"wayback/cdx{urlsplit(url).path}-to-{today:%Y%m%d}.json",
                                        start=LISTING_HISTORY_START, end=f"{today:%Y%m%d}"))
        rows = read_listing(raw_root / listings[-1])
        first_capture = {}                        # each content's first successful capture
        for row in rows:
            if row.statuscode == "200":
                first_capture.setdefault(row.digest, row)
        seen = {row.digest for row in rows if first <= row.time.date() <= last}
        pages += [copy for digest in sorted(seen & first_capture.keys(), key=lambda d: first_capture[d].timestamp)
                  if (copy := capture_copy(raw_root, first_capture[digest].original,
                                           first_capture[digest].timestamp, page_name(url),
                                           digest=digest, complete=parses_to_end))]
    if not pages and contact_email is None:
        raise ValueError(f"the Archive holds no whole copy of the listing page in {first}..{last}, "
                         "so nothing names the files: give a contact address for sec.gov")
    sec = contact_headers(contact_email) if contact_email else None
    if sec is not None:
        hrefs = listing_halves(capture_url(raw_root, "listing/live.html", LISTING_URL,
                                           headers=sec).path.read_bytes())
    else:                                         # each file's href in the newest copy that links it
        hrefs = {}
        for page in sorted(pages, key=lambda copy: copy_time(copy.url)):
            hrefs.update(listing_halves(read_copy(partial(load_capture, raw_root), page.locator)))
    for half in halves:
        href = hrefs.get(half)
        listed = [] if href is None else [href if href.startswith("http") else SEC + href]
        urls = [*listed, *EARLIER_URLS.get(half, []), *([FOIA_URL.format(half=half)] if half in FOIA_HALVES else [])]
        if not urls:
            continue                              # the Adapter's Gap no_copy
        reference = None
        if sec is not None and listed:
            reference = read_file(_capture_from_sec(raw_root, listed[0], sec).path.read_bytes()).member
        # Not saved: the Adapter reads the copies, not this listing.
        rows = sorted((row for each in urls for row in first_of_each_content(list_captures(
            each, start=f"{half_end(half):%Y%m%d}", end=f"{today:%Y%m%d}"))),
            key=lambda row: row.timestamp)
        if reference is None:                     # the newest whole copy is the file read
            reference = next((member for row in reversed(rows) if (member := _member(raw_root, row))), None)
            if reference is None:
                continue                          # no whole copy: the Adapter's Gap no_copy
        for row in rows:                          # earliest first
            if _member(raw_root, row) == reference:
                break
    write_selection(raw_root, {"start_half": selection["start_half"],
                               "end_half": selection["end_half"], "listings": listings})
    return dict(selection)


def _member(raw_root: Path, row: CdxRow) -> bytes | None:
    """Capture the zip copy of a CDX row; its text, or None when the Archive gave no whole copy."""
    copy = capture_copy(raw_root, row.original, row.timestamp, row.original.rsplit("/", 1)[-1],
                        digest=row.digest, complete=_is_whole)
    return None if copy is None else read_file(read_copy(partial(load_capture, raw_root), copy.locator)).member


def _is_whole(body: bytes) -> bool:
    """The crawler cut some zips; one that does not parse to its trailer is not a copy."""
    try:
        read_file(body)
    except (ValueError, zipfile.BadZipFile):
        return False
    return True


def _capture_from_sec(raw_root: Path, url: str, headers: dict[str, str]) -> CapturedArtifact:
    """Save a file as sec.gov serves it today as ``zips/<name>``, and its response headers
    (which hold its Last-Modified) as ``zips/<name>.headers.json``. A saved file is reused."""
    filename = f"zips/{url.rsplit('/', 1)[-1]}"
    if (raw_root / f"{filename}.headers.json").exists():
        return load_capture(raw_root, filename)
    time.sleep(SEC_PAUSE)
    with httpx.Client(timeout=120.0, follow_redirects=True, headers=headers) as client:
        response = client.get(url)
        response.raise_for_status()
    now = datetime.now(UTC)
    saved = record_capture(raw_root, filename, url, response.content, captured_at=now,
                           content_type=response.headers.get("content-type"), final_url=str(response.url))
    record_capture(raw_root, f"{filename}.headers.json", url,
                   json.dumps(dict(response.headers), indent=1, sort_keys=True).encode() + b"\n",
                   captured_at=now, content_type="application/json", final_url=str(response.url))
    return saved
