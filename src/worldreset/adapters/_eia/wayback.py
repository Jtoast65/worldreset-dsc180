"""EIA's own capture of Wayback copies, kept for the copies the six EIA Sources' samples hold.

These save a copy through ``capture_url``, which decodes a gzip-stored copy (so its bytes do not
hash to the CDX digest), under the timestamp asked for; when the Archive redirects to another
capture, the sidecar's ``url`` names the capture served, and the Adapters read the time from it
(``copy_time``). A new Source uses ``worldreset.adapters.wayback.capture_copy``, which keeps the
bytes as sent and files them under the capture served. ``capture_copy`` and ``capture_copies``
here go when the EIA samples are captured again as wire bytes. Listing, picking, pacing and the
copy time are the shared module's.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import httpx

from worldreset.adapters.capture import capture_url
from worldreset.adapters.wayback import copy_url, first_of_each_content, list_captures, politely


def capture_copy(raw_root: Path, url: str, timestamp: str, name: str,
                 headers: Mapping[str, str] | None = None) -> str | None:
    """Save one copy as ``wayback/<timestamp>/<name>`` (reused when already saved); None when the
    Archive lists it but no longer serves it (a 4xx other than 429), or keeps cutting it off. A
    429 or 5xx that outlasts every retry raises."""
    filename = f"wayback/{timestamp}/{name}"
    if not (Path(raw_root) / filename).exists():
        try:
            politely(lambda: capture_url(raw_root, filename, copy_url(timestamp, url), headers=headers,
                                         timeout=120.0))
        except httpx.RemoteProtocolError:
            return None
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 429 or error.response.status_code >= 500:
                raise
            return None
    return filename


def capture_copies(raw_root: Path, url: str, name: str, *, start: str, end: str) -> list[str]:
    """Capture the first copy of each run of equal content between ``start`` and ``end``
    (``YYYYMMDD``) and return the filenames saved under ``raw_root``."""
    saved = (capture_copy(raw_root, url, row.timestamp, name)
             for row in first_of_each_content(list_captures(url, start=start, end=end)))
    return [filename for filename in saved if filename]


def daily_copies(url: str, *, start: str, end: str) -> list[str]:
    """Timestamps of the first successful capture of each UTC day between ``start`` and ``end``.

    EIA's dating walks (``eia-electricity-epm``, ``eia-steo``) were written over these (the CDX
    API's ``collapse=timestamp:8``) and their samples captured with them, so they keep the first;
    a new Source picks the last of each day (``last_of_each_day``).
    """
    days: dict[str, str] = {}
    for row in list_captures(url, start=start, end=end):
        if row.statuscode == "200":
            days.setdefault(row.timestamp[:8], row.timestamp)
    return list(days.values())
