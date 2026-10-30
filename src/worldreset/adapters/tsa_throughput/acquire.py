"""Capture TSA passenger-volume pages from Wayback (see README.md)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, contact_headers, write_selection

# The 11:08 ET print of 12/1/2024, its revision by 12/24, the 2020 weekday table, and a
# 2025 page that still ends at 12/22.
SAMPLE: dict[str, Any] = {
    "dates": ["2020-03-19", "2024-12-01", "2025-12-22"],
    "snapshots": [
        {
            "filename": "volumes/20200321020324.html",
            "captured_at": "2020-03-21T02:03:24Z",
            "url": "https://web.archive.org/web/20200321020324id_/https://www.tsa.gov/coronavirus/passenger-throughput",
        },
        {
            "filename": "volumes/20241202160832.html",
            "captured_at": "2024-12-02T16:08:32Z",
            "url": "https://web.archive.org/web/20241202160832id_/https://www.tsa.gov/travel/passenger-volumes",
        },
        {
            "filename": "volumes/20241224055122.html",
            "captured_at": "2024-12-24T05:51:22Z",
            "url": "https://web.archive.org/web/20241224055122id_/https://www.tsa.gov/travel/passenger-volumes",
        },
        {
            "filename": "volumes/20251224023408.html",
            "captured_at": "2025-12-24T02:34:08Z",
            "url": "https://web.archive.org/web/20251224023408id_/https://www.tsa.gov/travel/passenger-volumes",
        },
    ],
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save each Wayback page the selection names and write selection.json."""
    headers = contact_headers(contact_email)
    root = Path(raw_root)
    chosen = dict(selection)
    for item in chosen.get("snapshots") or []:
        capture_url(root, item["filename"], item["url"], headers=headers, timeout=180,
                    max_bytes=8_000_000)
    write_selection(root, chosen)
    return chosen
