"""Capture the Wayback copies of Spotify's public weekly charts endpoint and write selection.json
(see README.md)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import write_selection
from worldreset.adapters.spotify_charts_weekly.adapter import ENDPOINT, parse_weeks
from worldreset.adapters.wayback import (
    capture_copy,
    capture_listing,
    copy_url,
    first_of_each_content,
    read_listing,
)

# A chart week (ending Thursday W) is shown from the Friday after (2024-03-07 by 2024-03-08
# 22:05, 2026-08-27 by 2026-08-28 23:01) until the next week replaces it; two weeks past the last
# Thursday also cover a week posted late.
LAG_DAYS = 14

# The sample in samples/spotify-charts-weekly/: the weeks ending 2021-11-04 and 2021-11-11. The
# endpoint's first four captures (2021-11-10..11) all show 2021-11-04; the next is 2022-01-04,
# so 2021-11-11 is a Gap for each chart.
SAMPLE: dict[str, Any] = {"start_week": "2021-11-04", "end_week": "2021-11-11"}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save the Archive's listing of the endpoint from ``start_week`` to ``LAG_DAYS`` past
    ``end_week`` (``listing``) and the first capture of each new content, list the copies
    (``copies``) and the captures the Archive would not serve whole (``unserved``) in the
    selection, and write it. A rerun reuses every saved file. ``contact_email`` is unused: the
    Archive asks for none."""
    del contact_email
    root = Path(raw_root)
    chosen = dict(selection)
    weeks = parse_weeks(chosen)
    first, last = f"{weeks.first:%Y%m%d}", f"{weeks.last + timedelta(days=LAG_DAYS):%Y%m%d}"
    listing = capture_listing(root, ENDPOINT, f"wayback/cdx-charts-{first}-{last}.json",
                              start=first, end=last)
    chosen["listing"], chosen["copies"], chosen["unserved"] = listing, [], []
    for row in first_of_each_content(read_listing(root / listing)):
        copy = capture_copy(root, ENDPOINT, row.timestamp, "charts.json", digest=row.digest,
                            complete=lambda body: body.rstrip().endswith(b"}"))
        if copy is None:
            chosen["unserved"].append(copy_url(row.timestamp, ENDPOINT))
        else:
            chosen["copies"].append(copy.locator)
    write_selection(root, chosen)
    return chosen
