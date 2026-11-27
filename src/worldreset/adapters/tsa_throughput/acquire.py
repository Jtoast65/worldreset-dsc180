"""Capture the Wayback copies of TSA's passenger-volume pages and write selection.json (see
README.md)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import write_selection
from worldreset.adapters.tsa_throughput.adapter import parse_selection
from worldreset.adapters.wayback import (
    capture_copy,
    capture_listing,
    copy_url,
    first_of_each_content,
    read_listing,
)

# The page's two URLs: the coronavirus one until it began to redirect (2022-12-22 16:17 UTC),
# then the travel one. Each copy is saved as <name>.html under the capture it came from.
PAGES = {"passenger-throughput": "https://www.tsa.gov/coronavirus/passenger-throughput",
         "passenger-volumes": "https://www.tsa.gov/travel/passenger-volumes"}
# A year's own page. Since 2025 the main page holds only the current year, so the last days of
# a year can be on no copy of it (TSA did not update between 2025-12-22 and the new year); the
# year page is where they first appear (/2025 first captured 2026-01-02 17:04:16 UTC).
YEAR_PAGE = "https://www.tsa.gov/travel/passenger-volumes/{year}"

# The sample in samples/tsa-throughput/: the first 2020 table (2020-03-21, three copies), the
# one copy of the rolling 2021 table taken on 2021-01-15, and the year end of 2025
# (2025-12-28..2026-01-05: the main page still ends at 12/22 on 12-28 and holds only 2026 on
# 01-05; /2025 of 2026-01-02 holds the last nine days of 2025). The days are those the card
# names.
SAMPLE: dict[str, Any] = {
    "captures": [["2020-03-21", "2020-03-21"], ["2021-01-15", "2021-01-15"],
                 ["2025-12-28", "2026-01-05"]],
    "days": [["2019-03-21", "2019-03-21"], ["2019-07-01", "2019-07-01"],
             ["2019-12-31", "2020-01-03"], ["2020-03-19", "2020-03-19"],
             ["2020-06-29", "2020-06-29"], ["2020-12-30", "2021-01-01"],
             ["2025-12-22", "2025-12-31"]],
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """For each capture window of ``captures`` (UTC days, both included), save the Archive's
    listing of both page URLs and of the year page of every year ``days`` names (``listings``),
    capture the first copy of each run of equal content (``copies``), list the captures the
    Archive would not serve whole (``unserved``), and write the selection. A rerun reuses every
    saved file. ``contact_email`` is unused: the Archive asks for none."""
    del contact_email
    root = Path(raw_root)
    chosen = dict(selection)
    years = sorted({year for first, last in parse_selection(chosen).days
                    for year in range(first.year, last.year + 1)})
    chosen["listings"], chosen["copies"], chosen["unserved"] = [], [], []
    for start, end in chosen["captures"]:
        first, last = start.replace("-", ""), end.replace("-", "")
        # A year's page is first captured after the year ends (/2019../2023 in January 2024,
        # /2024 on 2025-01-06, /2025 on 2026-01-02; no /2026 by 2026-09-14), so a window that
        # ends within year Y or before lists no /Y.
        urls = {**PAGES, **{f"passenger-volumes-{year}": YEAR_PAGE.format(year=year)
                            for year in years if year < int(last[:4])}}
        for name, url in urls.items():
            listing = capture_listing(root, url, f"wayback/cdx-{name}-{first}-{last}.json",
                                      start=first, end=last)
            chosen["listings"].append(listing)
            for row in first_of_each_content(read_listing(root / listing)):
                copy = capture_copy(root, url, row.timestamp, f"{name}.html", digest=row.digest,
                                    complete=_whole_page)
                if copy is None:
                    chosen["unserved"].append(copy_url(row.timestamp, url))
                elif copy.locator not in chosen["copies"]:     # windows may overlap
                    chosen["copies"].append(copy.locator)
    write_selection(root, chosen)
    return chosen


def _whole_page(body: bytes) -> bool:
    """Every copy read so far ends with its closing html tag; a body cut midway does not."""
    return body.rstrip().endswith(b"</html>")
