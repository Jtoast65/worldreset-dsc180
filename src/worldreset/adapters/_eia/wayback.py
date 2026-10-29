"""Find and capture the Wayback Machine's copies of an EIA URL (for release-day evidence).

The CDX API lists the captures of a URL; each copy is fetched unmodified with the ``id_`` flag
and saved as ``wayback/<timestamp>/<name>``. web.archive.org refuses connections from some cloud
hosts: run the backfill where it answers, or save the copies from a browser into the same paths.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import httpx

from worldreset.adapters.capture import capture_url

CDX = "https://web.archive.org/cdx/search/cdx"


def copy_url(timestamp: str, url: str) -> str:
    return f"https://web.archive.org/web/{timestamp}id_/{url}"


def list_copies(url: str, *, start: str, end: str, headers: Mapping[str, str] | None = None) -> list[str]:
    """Timestamps (``YYYYMMDDhhmmss``) of the distinct successful captures of ``url`` between
    ``start`` and ``end`` (``YYYYMMDD``), one per content digest."""
    params = {"url": url, "output": "json", "from": start, "to": end,
              "filter": "statuscode:200", "collapse": "digest", "fl": "timestamp"}
    response = httpx.get(CDX, params=params, headers=dict(headers or {}), timeout=60.0)
    response.raise_for_status()
    rows = json.loads(response.text or "[]")
    return [row[0] for row in rows[1:]]


def capture_copies(raw_root: Path, url: str, name: str, *, start: str, end: str,
                   headers: Mapping[str, str] | None = None) -> list[str]:
    """Capture every copy and return the filenames saved under ``raw_root``."""
    saved = []
    for timestamp in list_copies(url, start=start, end=end, headers=headers):
        filename = f"wayback/{timestamp}/{name}"
        capture_url(raw_root, filename, copy_url(timestamp, url), headers=headers, timeout=120.0)
        saved.append(filename)
    return saved
