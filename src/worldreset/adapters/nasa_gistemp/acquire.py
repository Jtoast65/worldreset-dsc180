"""Capture GISTEMP's global table, its copies in the Wayback Machine and the release-dates page.

Today's ``GLB.Ts+dSST.txt``, ``GLB.Ts+dSST.csv`` and ``release_dates.html`` come from
data.giss.nasa.gov. GISTEMP overwrites the table every month, so its vintages exist only in the
Archive: unless ``wayback`` is false (for a machine the Archive refuses), the listings of the v4
txt and csv, of the v3 txt (read only before the first v4 copy) and of the release-dates page are
saved, with one copy of each content (``first_of_each_content``) from the last one before
``start_day`` on.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.nasa_gistemp.tables import CSV_TITLE, TXT_TITLE
from worldreset.adapters.wayback import (
    CdxRow,
    capture_copy,
    capture_listing,
    first_of_each_content,
    read_listing,
)

SITE = "https://data.giss.nasa.gov/gistemp/"
FILES = {
    "v4_txt": SITE + "tabledata_v4/GLB.Ts+dSST.txt",
    "v4_csv": SITE + "tabledata_v4/GLB.Ts+dSST.csv",
    "v3_txt": SITE + "tabledata_v3/GLB.Ts+dSST.txt",
}
RELEASE_DATES = SITE + "release_dates.html"

# The sample in samples/nasa-gistemp/ (2026-12-02, from the cloud, which the Archive refuses):
# today's files only, read for three months.
SAMPLE: dict[str, Any] = {"start_day": "2017-01-01", "end_day": "2026-12-02",
                          "months": ["2019-06", "2023-07", "2026-10"], "wayback": False}
BACKFILL: dict[str, Any] = {"start_day": "2017-01-01", "end_day": "2026-08-31", "months": None,
                            "wayback": True}


def _complete(kind: str) -> Any:
    title = (CSV_TITLE if kind.endswith("csv") else TXT_TITLE).encode()
    # The txt ends with its "Divide by 100" note, the csv with the last year's row.
    if kind.endswith("csv"):
        return lambda body: title in body[:200] and body.rstrip().count(b"\n") > 100
    return lambda body: title in body and b"Divide by 100" in body


def _picks(rows: list[CdxRow], start: str) -> list[CdxRow]:
    """One row per content from the last one before ``start`` (YYYYMMDD) on."""
    firsts = first_of_each_content(rows)
    before = [row for row in firsts if row.timestamp[:8] < start]
    return before[-1:] + [row for row in firsts if row.timestamp[:8] >= start]


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture today's files and, unless ``wayback`` is false, the Archive's copies; then write
    selection.json. NASA asks for no contact header."""
    del contact_email
    raw_root = Path(raw_root)
    start = selection["start_day"].replace("-", "")
    end = selection["end_day"].replace("-", "")
    today = {kind: capture_url(raw_root, f"files/{kind}/{url.rsplit('/', 1)[1]}", url,
                               timeout=120.0).locator for kind, url in FILES.items()
             if kind != "v3_txt"}
    today["release_dates"] = capture_url(raw_root, "files/release_dates.html",
                                         RELEASE_DATES).locator
    copies: list[dict[str, str]] = []
    listings: dict[str, str] = {}
    release_copies: list[str] = []
    wayback = selection.get("wayback", True)
    if wayback:
        first_v4 = None
        for kind in ("v4_txt", "v4_csv", "v3_txt"):
            url = FILES[kind]
            listing = capture_listing(raw_root, url, f"wayback-listings/{kind}.json",
                                      start="20150101", end=end)
            listings[kind] = listing
            rows = _picks(read_listing(raw_root / listing), start)
            if kind == "v4_txt" and rows:
                first_v4 = rows[0].timestamp
            if kind == "v3_txt":
                rows = [row for row in rows if first_v4 is None or row.timestamp < first_v4]
            for row in rows:
                copy = capture_copy(raw_root, row.original or url, row.timestamp,
                                    f"{kind}-{url.rsplit('/', 1)[1]}", digest=row.digest,
                                    complete=_complete(kind))
                if copy is not None:
                    copies.append({"kind": kind, "file": copy.locator})
        listing = capture_listing(raw_root, RELEASE_DATES, "wayback-listings/release_dates.json",
                                  start="20220101", end=end)
        listings["release_dates"] = listing
        for row in first_of_each_content(read_listing(raw_root / listing)):
            copy = capture_copy(raw_root, row.original or RELEASE_DATES, row.timestamp,
                                "release_dates.html", digest=row.digest)
            if copy is not None:
                release_copies.append(copy.locator)
    result = {"start_day": selection["start_day"], "end_day": selection["end_day"],
              "months": selection.get("months"), "today": today, "copies": copies,
              "release_dates": release_copies, "listings": listings,
              **({"wayback": False} if not wayback else {})}
    write_selection(raw_root, result)
    return result
