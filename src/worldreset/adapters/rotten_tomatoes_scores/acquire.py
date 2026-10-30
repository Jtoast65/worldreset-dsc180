"""Capture Wayback copies of Rotten Tomatoes film pages (see README.md).

The full film list is selection data. This sample is two captures of one film, enough to show
a score change. Pace is one request every few seconds, with retries. ``id_`` bytes are gunzipped.
"""

from __future__ import annotations

import gzip
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from worldreset.adapters.capture import contact_headers, record_capture, write_selection

_PAUSE = 4.0
_ATTEMPTS = 5
SAMPLE: dict[str, Any] = {
    "films": [{"path": "m/oppenheimer_2023", "aliases": []}],
    "captures": [
        {"path": "m/oppenheimer_2023", "filename": "m/oppenheimer_2023/20230721030529.html",
         "captured_at": "2023-07-21T03:05:29Z",
         "url": "https://web.archive.org/web/20230721030529id_/https://www.rottentomatoes.com/m/oppenheimer_2023"},
        {"path": "m/oppenheimer_2023", "filename": "m/oppenheimer_2023/20230901142805.html",
         "captured_at": "2023-09-01T14:28:05Z",
         "url": "https://web.archive.org/web/20230901142805id_/https://www.rottentomatoes.com/m/oppenheimer_2023"},
    ],
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save each capture the selection names and write selection.json. An existing file is kept."""
    headers = contact_headers(contact_email)
    root = Path(raw_root)
    for item in selection.get("captures") or []:
        filename = str(item["filename"])
        if (root / filename).exists():
            continue
        body = _get(str(item["url"]), headers)
        if body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        record_capture(root, filename, str(item["url"]), body, captured_at=datetime.now(UTC),
                       content_type="text/html")
        time.sleep(_PAUSE)
    written = dict(selection)
    write_selection(root, written)
    return written


def _get(url: str, headers: dict[str, str]) -> bytes:
    request_headers = {"User-Agent": "WorldReset-research/0.1 (source archive capture)"}
    request_headers.update(headers)
    last: Exception | None = None
    for attempt in range(_ATTEMPTS):
        try:
            with httpx.Client(timeout=90.0, follow_redirects=True, headers=request_headers) as client:
                response = client.get(url)
                response.raise_for_status()
                return response.content
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in {429, 500, 502, 503, 504}:
                raise
            last = exc
            time.sleep(min(60.0, _PAUSE * 2**attempt))
    assert last is not None
    raise last
