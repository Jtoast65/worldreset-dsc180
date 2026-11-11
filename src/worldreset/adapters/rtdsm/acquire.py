"""Capture the RTDSM vintage matrices a selection names and write its selection.json.

Each variable is one workbook of the Philadelphia Fed's "complete vintage history" downloads;
the first/second/third files of the diagonal check come from the same folder. A workbook holds
every vintage, so the time range (``first_vintage``/``last_vintage``) is applied by the Adapter.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.rtdsm.adapter import VARIABLES

BASE = ("https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/real-time-data/"
        "data-files/xlsx/")

# The sample in samples/rtdsm/: PCPI vintages 2025M10 (newest month 2025:09), 2025M11 (adds no
# month: October 2025 CPI was never collected) and 2025M12 (prints November and shows the
# October hole), observations from 2024:01, and the PCPI first/second/third file.
SAMPLE: dict[str, Any] = {
    "variables": ["PCPI"], "first_vintage": "2025-10", "last_vintage": "2025-12",
    "first_observation": "2024:01", "check_files": {"PCPI": "pcpi_first_second_third.xlsx"},
}
# The backfill: every variable, vintages 2017-01..2026-08, and the three check files.
BACKFILL: dict[str, Any] = {
    "variables": list(VARIABLES), "first_vintage": "2017-01", "last_vintage": "2026-08",
    "check_files": {"PCPI": "pcpi_first_second_third.xlsx",
                    "EMPLOY": "employ_level_first_second_third.xlsx",
                    "ROUTPUT": "routput_first_second_third.xlsx"},
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture each selected variable's workbook and each check file (one request each), then
    write selection.json. The Philadelphia Fed asks for no contact header; ``contact_email``
    is unused."""
    del contact_email
    files = [VARIABLES[code].file for code in selection["variables"]]
    files += list(selection.get("check_files", {}).values())
    for name in files:
        capture_url(raw_root, name, BASE + name)
    write_selection(raw_root, selection)
    return dict(selection)
