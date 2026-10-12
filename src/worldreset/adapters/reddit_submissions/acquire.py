"""Capture Reddit submissions from the Arctic Shift API (see README.md).

Every page of each selected (subreddit, day) is saved as a filtered copy without author fields
under ``submissions/<subreddit>/<day>/page-NNNN.json``. The capture itself (pacing, retries, the
author filter, the page chain) is shared with ``reddit-comment-bundles``:
``worldreset.adapters._reddit.acquire``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._reddit.acquire import SAMPLE_MAX_PAGES, acquire_selection

# The sample in samples/reddit-submissions/ (samples/README.md), every page of each stream:
# r/CredibleDefense on 2019-06-15 (a day the archive captured about 108 days late; it holds no
# submissions), and, next to the news sample's days, r/CredibleDefense and r/geopolitics on
# 2026-08-01 and 02 and r/worldnews on 2026-08-01.
SAMPLE: dict[str, Any] = {"parts": [
    {"subreddits": ["CredibleDefense"], "start_day": "2019-06-15", "end_day": "2019-06-15"},
    {"subreddits": ["CredibleDefense", "geopolitics"], "start_day": "2026-08-01", "end_day": "2026-08-02"},
    {"subreddits": ["worldnews"], "start_day": "2026-08-01", "end_day": "2026-08-01"},
]}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the submission pages ``selection`` names (``SAMPLE`` for the sample, any other
    range for a backfill) and write its selection.json. ``contact_email`` is not sent."""
    del contact_email
    return acquire_selection(raw_root, selection, "submission", max_pages=SAMPLE_MAX_PAGES)
