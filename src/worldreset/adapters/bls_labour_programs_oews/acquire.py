"""Capture the OEWS news releases and their national estimates for a selection and write its
selection.json.

The listing is https://www.bls.gov/bls/news-release/home.htm (every program's archive); each release's archive page is
``/news.release/archives/ocwage_MMDDYYYY.htm`` (with a release-day Wayback copy of
``ocwage.nr0.htm`` when the archive page is not the first print, ``_bls_news_release``). The
national file of the May estimates a release announces is
``https://www.bls.gov/oes/special-requests/oesm<yy>nat.zip``. Pass ``--contact-email``: bls.gov
refuses requests without a contact.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._bls_news_release.acquire import acquire_releases
from worldreset.adapters._bls_news_release.release import Page
from worldreset.adapters.bls_labour_programs_oews.adapter import BASE_URL, estimate_year
from worldreset.adapters.capture import capture_url, write_selection

# The sample in samples/bls-labour-programs-oews/ (Xinyue, 2026-11-28): the May 2024 estimates,
# released 2025-04-02; the whole national file is kept, and ``groups`` reads the all-occupations
# total and the 22 major groups.
SAMPLE: dict[str, Any] = {"start_day": "2025-04-02", "end_day": "2025-04-02",
                          "days": ["2025-04-02"], "groups": ["total", "major"]}


def zip_url(year: int) -> str:
    return f"{BASE_URL}/oes/special-requests/oesm{year % 100:02d}nat.zip"


def _national_file(raw_root: Path, page: Page, entry: dict[str, Any],
                   headers: Mapping[str, str]) -> None:
    year = estimate_year(page.text)
    name = f"data/oesm{year % 100:02d}nat.zip"
    capture_url(raw_root, name, zip_url(year), headers=headers, timeout=120.0)
    entry.update({"year": year, "data": name})


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the listing, the selected releases' pages and national files, then write
    selection.json."""
    result = acquire_releases(raw_root, selection, stem="ocwage", program="home",
                              contact_email=contact_email, extra=_national_file)
    write_selection(raw_root, result)
    return result
