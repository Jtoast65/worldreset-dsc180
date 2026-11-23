"""Capture what an RTDSM selection needs and write its selection.json:

- each selected variable's workbook from the Philadelphia Fed's "complete vintage history"
  folder, and the first/second/third files of the diagonal check from the same folder (a
  workbook holds every vintage, so the Adapter applies ``first_vintage``/``last_vintage``);
- for the BLS variables, a Wayback copy of BLS's release archive page of each program, listed as
  ``bls_pages`` (bls.gov refuses scripts): the newest copy, which lists every release the
  selection's vintages need, since the pages only grow;
- for the GDP variables, the BEA release page of each held vintage (``BEA_LATE``) the window
  holds.
"""

from __future__ import annotations

import calendar
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.rtdsm.adapter import BEA_LATE, BLS_PAGES, VARIABLES, bea_file
from worldreset.adapters.wayback import capture_copy, last_of_each_day, list_captures

BASE = ("https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/real-time-data/"
        "data-files/xlsx/")
COPY_TRIES = 3

# The sample in samples/rtdsm/: PCPI vintages 2025M10 (newest month 2025:09), 2025M11 (adds no
# month: October 2025 CPI was never collected) and 2025M12 (prints November and shows the
# October hole), observations from 2024:01, and the PCPI first/second/third file.
SAMPLE: dict[str, Any] = {
    "variables": ["PCPI"], "first_vintage": "2025-10", "last_vintage": "2025-12",
    "first_observation": "2024:01", "check_files": {"PCPI": "pcpi_first_second_third.xlsx"},
}
# The backfill: every variable and the three check files. Vintages from 2016-11, so that an As-of
# time early in January 2017 sees the vintages then current (RUC16Q4 is the 2016-11 vintage).
BACKFILL: dict[str, Any] = {
    "variables": list(VARIABLES), "first_vintage": "2016-11", "last_vintage": "2026-08",
    "check_files": {"PCPI": "pcpi_first_second_third.xlsx",
                    "EMPLOY": "employ_level_first_second_third.xlsx",
                    "ROUTPUT": "routput_first_second_third.xlsx"},
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the workbooks, check files and evidence pages (one request each, plus one CDX
    listing per BLS page), then write selection.json. The Philadelphia Fed asks for no contact
    header; ``contact_email`` is unused."""
    del contact_email
    chosen = dict(selection)
    variables = [VARIABLES[code] for code in chosen["variables"]]
    for name in [v.file for v in variables] + list(chosen.get("check_files", {}).values()):
        capture_url(raw_root, name, BASE + name)
    if any(v.bls is None for v in variables):
        for month, url in BEA_LATE.items():
            if chosen["first_vintage"] <= month <= chosen["last_vintage"]:
                capture_url(raw_root, bea_file(url), url)
    after = _month_end(chosen["last_vintage"]) + timedelta(days=1)
    chosen["bls_pages"] = {program: _bls_copy(raw_root, program, after)
                           for program in dict.fromkeys(v.bls for v in variables if v.bls)}
    write_selection(raw_root, chosen)
    return chosen


def _bls_copy(raw_root: Path, program: str, after: date) -> str:
    """Capture the newest Wayback copy of ``program``'s archive page made from ``after`` (the day
    after the last selected vintage month) on, trying older ones when the Archive cuts it."""
    url = BLS_PAGES[program]
    rows = list_captures(url, start=f"{after:%Y%m%d}", end=f"{datetime.now(UTC):%Y%m%d}")
    for row in reversed(last_of_each_day(rows)[-COPY_TRIES:]):
        copy = capture_copy(raw_root, url, row.timestamp, f"{program}.htm", digest=row.digest,
                            complete=lambda body: b"</html>" in body)
        if copy is not None:
            return copy.locator
    raise RuntimeError(f"no whole Wayback copy of {url} made from {after} on")


def _month_end(month: str) -> date:
    year, number = int(month[:4]), int(month[5:])
    return date(year, number, calendar.monthrange(year, number)[1])
