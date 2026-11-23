"""Capture Eurostat GDP vintages (ei_na_q_vtg) and the euro-indicators feed for a selection."""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from worldreset.adapters._eurostat.feed import FEED_PAUSE_SECONDS, FEED_URL, feed_file
from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.eurostat_gdp.adapter import DATA_FILE, selected_quarters, shift

API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/ei_na_q_vtg"

# The sample in samples/eurostat-gdp/: euro area real GDP (seasonally and calendar adjusted) for
# 2025-Q1 at two REVDATEs: 2025-09-05, the t+65 release of 2025-Q2, and 2025-10-20, a database
# update with no release, which revised every quarter. Feed page 1 (2023-07..2026-11) holds the
# releases.
SAMPLE: dict[str, Any] = {"geos": ["EA"], "s_adj": ["SCA"],
                          "quarters": {"from": "2025-Q1", "to": "2025-Q1"},
                          "revdates": ["2025-09-05", "2025-10-20"], "feed_pages": [1]}
# The backfill: every REVDATE of both areas, both adjustments.
BACKFILL: dict[str, Any] = {"geos": ["EA", "EU"], "s_adj": ["SCA", "NSA"],
                            "quarters": {"from": "2016-Q1", "to": "2026-Q2"}, "revdates": None,
                            "feed_pages": list(range(1, 10))}


def data_url(selection: Mapping[str, Any]) -> str:
    first, last = selected_quarters(dict(selection))
    since = "{}-Q{}".format(*shift(first, -4))      # four quarters more, for y/y growth
    query: list[tuple[str, str]] = [("format", "JSON"), ("lang", "EN")]
    query += [("geo", geo) for geo in selection["geos"]]
    query += [("s_adj", s_adj) for s_adj in selection["s_adj"]]
    query += [("sinceTimePeriod", since), ("untilTimePeriod", "{}-Q{}".format(*last))]
    query += [("revdate", revdate) for revdate in selection.get("revdates") or ()]
    return f"{API}?{urlencode(query)}"


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the vintages answer and each named feed page, then write selection.json.
    Eurostat asks for no contact header; ``contact_email`` is unused."""
    del contact_email
    capture_url(raw_root, DATA_FILE, data_url(selection), timeout=120.0)
    for index, page in enumerate(selection["feed_pages"]):
        if index and not (Path(raw_root) / feed_file(page)).exists():
            time.sleep(FEED_PAUSE_SECONDS)
        capture_url(raw_root, feed_file(page), FEED_URL.format(page=page), timeout=120.0)
    write_selection(raw_root, selection)
    return dict(selection)
