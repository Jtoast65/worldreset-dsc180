"""Capture the JOLTS news releases for a selection and write its selection.json.

The listing is https://www.bls.gov/bls/news-release/jolts.htm; each release's archive page is
``/news.release/archives/jolts_MMDDYYYY.htm``. Where an archive page is not the first print (a
reissue note, or a Last Modified Date after the release day), a Wayback copy of
``jolts.nr0.htm`` taken on the release day is sought too (``_bls_news_release``). Pass
``--contact-email``: bls.gov refuses requests without a contact.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._bls_news_release.acquire import acquire_releases
from worldreset.adapters.capture import write_selection

# The sample in samples/bls-labour-programs-jolts/ (Xinyue, 2026-11-28): the release of
# 2020-06-09 (last modified 2020-06-24, no reissue note: its first print needs a release-day copy)
# and the December 2025 release, moved by the 2026 lapse to 2026-02-05 (14 tables).
SAMPLE: dict[str, Any] = {"start_day": "2020-06-09", "end_day": "2026-02-05",
                          "days": ["2020-06-09", "2026-02-05"]}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the listing, the selected releases' archive pages and any release-day copies,
    then write selection.json."""
    result = acquire_releases(raw_root, selection, stem="jolts", program="jolts",
                              contact_email=contact_email)
    write_selection(raw_root, result)
    return result
