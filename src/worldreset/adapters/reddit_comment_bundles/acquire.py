"""Capture Reddit comments from the Arctic Shift API (see README.md).

Every page of each selected (subreddit, day) is saved as a filtered copy without author fields
under ``comments/<subreddit>/<day>/page-NNNN.json``. The capture itself (pacing, retries, the
author filter, the page chain) is shared with ``reddit-submissions``:
``worldreset.adapters._reddit.acquire``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._reddit.acquire import SAMPLE_MAX_PAGES, acquire_selection

# The sample in samples/reddit-comment-bundles/ (samples/README.md), every page of each stream:
# r/CredibleDefense on 2019-06-15 (a day the archive captured about 108 days late, two comments
# edited before then) and, next to the news sample's days, on 2026-08-01 and 02. The comments of
# r/geopolitics (1.6 MB for the two days) and r/worldnews (about 12,000 a day) are left out.
SAMPLE: dict[str, Any] = {"parts": [
    {"subreddits": ["CredibleDefense"], "start_day": "2019-06-15", "end_day": "2019-06-15"},
    {"subreddits": ["CredibleDefense"], "start_day": "2026-08-01", "end_day": "2026-08-02"},
]}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the comment pages ``selection`` names (``SAMPLE`` for the sample, any other range
    for a backfill) and write its selection.json. ``contact_email`` is not sent."""
    del contact_email
    return acquire_selection(raw_root, selection, "comment", max_pages=SAMPLE_MAX_PAGES)
