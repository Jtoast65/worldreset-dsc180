"""Capture Spotify's public weekly charts JSON from Wayback (see README.md)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, contact_headers, write_selection

# Two captures of different chart weeks. Dated spotifycharts.com and kworb weekly pages are
# not part of this Source.
SAMPLE: dict[str, Any] = {
    "captures": [
        {
            "filename": "weekly/20211110164754.json",
            "captured_at": "2021-11-10T16:47:54Z",
            "url": "https://web.archive.org/web/20211110164754id_/https://charts-spotify-com-service.spotify.com/public/v0/charts",
        },
        {
            "filename": "weekly/20240314225514.json",
            "captured_at": "2024-03-14T22:55:14Z",
            "url": "https://web.archive.org/web/20240314225514id_/https://charts-spotify-com-service.spotify.com/public/v0/charts",
        },
    ],
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save each weekly payload the selection names and write selection.json."""
    headers = contact_headers(contact_email)
    root = Path(raw_root)
    chosen = dict(selection)
    for item in chosen.get("captures") or []:
        capture_url(root, item["filename"], item["url"], headers=headers, timeout=180)
    write_selection(root, chosen)
    return chosen
