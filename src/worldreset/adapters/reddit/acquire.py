"""Capture a bounded sample of Reddit submissions and comments from the Arctic Shift API.

Each API response page is saved as one Raw capture, with its sidecar (request URL, capture time,
SHA-256), under ``<raw_root>/<kind>s/<subreddit>/<day>/page-NNNN.json``: the names the Adapter
reads. A page is saved as a filtered copy: every key whose name starts with ``author`` is removed
from its items, at any depth (``adapter.without_authors``), and the sidecar's ``url`` is the
request URL plus ``#without=author*``, so it never pairs the API's URL with bytes the API does not
serve (``requested_url`` keeps the request itself). Text bodies are left as they are. A day is paged in ascending ``created_utc`` order. The API's ``after`` is exclusive, so
each next page starts one second before the last item of the page before it and the items
sharing that second come again (the Adapter collapses the copies). A page with fewer items than
the limit ends the day.

A page holds every other field the API returns: its ``fields=`` parameter cannot select
``edited``, which the time rule needs (the API answers 400 "'edited' is not a valid field",
2026-10-11).

Requests carry a generic User-Agent and nothing that identifies a person: Arctic Shift asks for
no contact or credentials, so ``contact_email`` is ignored. At most one request a second; a 429
(rate limit), a 422 (the API's query timeout), a 5xx or a dropped connection is retried after a
wait that doubles from 2 s (to 60 s) and is never shorter than the ``X-RateLimit-Reset`` the API
sends (up to 300 s).
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from worldreset.adapters.capture import (
    DEFAULT_MAX_BYTES,
    CapturedArtifact,
    load_capture,
    record_capture,
    write_selection,
)
from worldreset.adapters.reddit.adapter import (
    API,
    ENDPOINTS,
    FILTERED,
    day_bounds,
    page_name,
    read_selection,
    without_authors,
)

HEADERS = {"User-Agent": "WorldReset-research"}    # generic: no e-mail, name or account
PAGE_LIMIT = 100                                    # the API's largest fixed page
PAUSE_SECONDS = 1.0                                 # after each request: at most one a second
RETRIES = 5
TIMEOUT_SECONDS = 60.0
# The sample in samples/reddit/ (samples/README.md), every page of each stream: a day the archive
# captured about 108 days late (r/CredibleDefense 2019-06-15, two comments edited before then),
# and, next to the news sample's days, r/CredibleDefense submissions and comments on 2026-08-01
# and 02, r/geopolitics submissions on both days and r/worldnews submissions on 2026-08-01. The
# comments of r/geopolitics (1.6 MB for the two days) and r/worldnews (about 12,000 a day) are
# left out.
SAMPLE: dict[str, Any] = {"parts": [
    {"subreddits": ["CredibleDefense"], "start_day": "2019-06-15", "end_day": "2019-06-15",
     "kinds": ["submission", "comment"]},
    {"subreddits": ["CredibleDefense"], "start_day": "2026-08-01", "end_day": "2026-08-02",
     "kinds": ["submission", "comment"]},
    {"subreddits": ["geopolitics"], "start_day": "2026-08-01", "end_day": "2026-08-02",
     "kinds": ["submission"]},
    {"subreddits": ["worldnews"], "start_day": "2026-08-01", "end_day": "2026-08-01",
     "kinds": ["submission"]},
]}
SAMPLE_MAX_PAGES = 50                               # per stream; a longer one is a Gap, not a loss


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture what ``selection`` names (``SAMPLE`` for the sample, any other range for a
    backfill) and write its selection.json. ``contact_email`` is not sent."""
    del contact_email
    return acquire_selection(raw_root, selection, max_pages=SAMPLE_MAX_PAGES)


def acquire_selection(raw_root: Path, selection: Mapping[str, Any], *, page_limit: int = PAGE_LIMIT,
                      max_pages: int = 1000) -> dict[str, Any]:
    """Capture every page of each (kind, subreddit, day) stream the selection names, up to
    ``max_pages`` pages per stream, and write the selection the Adapter reads."""
    streams = read_selection(selection)             # refuses a bad selection before any request
    for day, subreddit, kind in streams:
        _capture_stream(Path(raw_root), kind, subreddit, day, page_limit=page_limit,
                        max_pages=max_pages)
    write_selection(raw_root, selection)
    return dict(selection)


def _capture_stream(raw_root: Path, kind: str, subreddit: str, day: date, *, page_limit: int,
                    max_pages: int) -> None:
    start, end = day_bounds(day)
    after = start - 1                               # exclusive: the day's first second is included
    for number in range(1, max_pages + 1):
        url = f"{API}/{ENDPOINTS[kind]}/search?" + urlencode(
            {"subreddit": subreddit, "after": after, "before": end, "limit": page_limit, "sort": "asc"})
        artifact = _fetch(raw_root, page_name(kind, subreddit, day, number), url)
        items = json.loads(artifact.path.read_bytes())["data"]
        if len(items) < page_limit:
            return
        last = max(int(item["created_utc"]) for item in items)
        if last - 1 <= after:
            raise RuntimeError(f"a full page of {kind}s shares one second at {last}; raise the limit")
        after = last - 1


def _fetch(raw_root: Path, filename: str, url: str) -> CapturedArtifact:
    """Fetch one page with pacing and retries, remove its author keys and record the filtered
    bytes; an existing capture of the same request is reused unfetched."""
    if (raw_root / filename).exists():
        prior = load_capture(raw_root, filename)
        if prior.requested_url != url:
            raise FileExistsError(f"capture URL differs at {prior.path}")
        return prior
    for attempt in range(RETRIES + 1):
        try:
            body, content_type, captured_at = _get(url)
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            if attempt == RETRIES or status not in (422, 429) and status < 500:
                raise
            time.sleep(_wait(attempt, error.response))
            continue
        except httpx.TransportError:
            if attempt == RETRIES:
                raise
            time.sleep(_wait(attempt))
            continue
        time.sleep(PAUSE_SECONDS)
        break
    else:
        raise AssertionError("unreachable")
    try:
        page = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        page = None
    if not isinstance(page, dict) or not isinstance(page.get("data"), list):
        raise TypeError(f"Arctic Shift returned no item list for {url}: {body[:200]!r}")
    # Key order and every decoded value stay as the API sent them; only author keys go.
    filtered = json.dumps(without_authors(page), ensure_ascii=False, separators=(",", ":")).encode()
    return record_capture(raw_root, filename, url, filtered, captured_at=captured_at,
                          content_type=content_type, final_url=url + FILTERED)


def _get(url: str) -> tuple[bytes, str | None, datetime]:
    """One GET with the generic User-Agent: the body, its content type and the time it was
    received in full (a conservative existence bound, as capture.capture_url takes it)."""
    with httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=True, headers=HEADERS) as client:
        response = client.get(url)
        response.raise_for_status()
        if len(response.content) > DEFAULT_MAX_BYTES:
            raise ValueError(f"capture exceeds {DEFAULT_MAX_BYTES} bytes: {url}")
        return response.content, response.headers.get("content-type"), datetime.now(UTC)


def _wait(attempt: int, response: httpx.Response | None = None) -> float:
    """Seconds before the next try: 2, 4, 8, ... up to 60, or the API's ``X-RateLimit-Reset``
    when that is longer (at most 300)."""
    backoff = min(2.0 * 2 ** attempt, 60.0)
    try:
        reset = float(response.headers.get("X-RateLimit-Reset", 0)) if response is not None else 0.0
    except ValueError:
        reset = 0.0
    return min(max(backoff, reset), 300.0)
