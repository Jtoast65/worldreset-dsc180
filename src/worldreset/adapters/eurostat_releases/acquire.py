"""Capture the euro-indicators feed pages, HICP first-release responses and release PDFs."""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._eurostat.feed import FEED_URL
from worldreset.adapters.capture import capture_url, write_selection

API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
TEN = ["CP00", "TOT_X_NRG", "TOT_X_NRG_FOOD_NP", "TOT_X_NRG_FOOD", "FOOD", "FOOD_P", "FOOD_NP",
       "NRG", "IGD_NNRG", "SERV"]
PAUSE = 4.0          # the listing rate-limits (429)

# The sample in samples/eurostat-releases/: the feed's first two pages (2020-11..2026-11), the
# HICP first-release responses for 2025-12 (prc_hicp_fp) and 2026-01 (prc_hicp_fpd, ECOICOP 2),
# and the re-uploaded PDF of 2-08122020-ap (GDP t+65 for 2020Q3, today's copy uploaded 2020-12-17).
SAMPLE: dict[str, Any] = {
    "feed_pages": ["feed/page-1.xml", "feed/page-2.xml"],
    "start_day": "2020-12-01", "end_day": "2026-03-31",
    "codes": ["2-08122020-ap", "2-07012026-ap", "2-19012026-ap", "2-04022026-ap", "2-25022026-ap"],
    "hicp": [{"filename": "hicp/prc_hicp_fp-2025-12.json", "month": "2025-12"},
             {"filename": "hicp/prc_hicp_fpd-2026-01.json", "month": "2026-01"}],
    "pdfs": [{"code": "2-08122020-ap", "filename": "pdf/2-08122020-AP-EN.pdf",
              "url": "https://ec.europa.eu/eurostat/documents/2995521/10662330/2-08122020-AP-EN.pdf/"
                     "1795cf84-4c30-9bae-33b0-b8a1755925c4?t=1608192223941"}],
}


def hicp_url(month: str) -> str:
    """prc_hicp_fp up to 2025-12, prc_hicp_fpd (ECOICOP 2, all-items coded TOTAL) from 2026-01."""
    fpd = month >= "2026-01"
    dim = "coicop18" if fpd else "coicop"
    codes = "".join(f"&{dim}={'TOTAL' if fpd and code == 'CP00' else code}" for code in TEN)
    dataset = "prc_hicp_fpd" if fpd else "prc_hicp_fp"
    return f"{API}/{dataset}?format=JSON&lang=EN&time={month}&unit=RCH_A&unit=RCH_M&unit=I15{codes}"


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture every feed page, HICP month and PDF the selection names. Eurostat asks for no
    contact header. A Wayback copy of a PDF (``wayback`` in a pdfs item) is captured separately
    with ``Accept-Encoding: identity`` (see README.md); web.archive.org refuses cloud hosts."""
    del contact_email
    for page in selection.get("feed_pages", []):
        number = int(page.rsplit("-", 1)[1].split(".")[0])
        capture_url(raw_root, page, FEED_URL.format(page=number), timeout=120)
        time.sleep(PAUSE)
    for item in selection.get("hicp", []):
        capture_url(raw_root, item["filename"], hicp_url(item["month"]), timeout=120)
    for item in selection.get("pdfs", []):
        capture_url(raw_root, item["filename"], item["url"], timeout=120)
    write_selection(raw_root, selection)
    return dict(selection)
