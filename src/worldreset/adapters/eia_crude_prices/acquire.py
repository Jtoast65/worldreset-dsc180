"""Capture EIA's WTI spot and CL futures workbooks and the WPSR archive page; write selection.json."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._eia.calendar import selected_days
from worldreset.adapters._eia.wpsr import ARCHIVE_URL
from worldreset.adapters.capture import capture_url, write_selection

WORKBOOK_URL = "https://www.eia.gov/dnav/pet/hist_xls/{name}"
# The full backfill reads all five workbooks.
ALL_FILES = ["RWTCd.xls", "RCLC1d.xls", "RCLC2d.xls", "RCLC3d.xls", "RCLC4d.xls"]

# The sample in samples/eia-crude-prices/: WTI spot (RWTCd.xls, 471 KB) and the first CL contract
# (RCLC1d.xls, 495 KB, whose last day at EIA is 2024-04-05) for 2024-03-25..2024-04-05, which
# crosses the Good Friday of 2024 (no price) and two WPSR releases, and the WPSR archive page
# (176 KB) for the release days.
SAMPLE: dict[str, Any] = {"files": ["RWTCd.xls", "RCLC1d.xls"], "archive": "wpsr-archive.html",
                          "start_day": "2024-03-25", "end_day": "2024-04-05"}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture each workbook ``files`` names and the archive page (one request each), then write
    selection.json. ``contact_email`` is unused (EIA asks for none)."""
    del contact_email
    selected_days(dict(selection))
    for name in selection["files"]:
        capture_url(raw_root, name, WORKBOOK_URL.format(name=name))
    capture_url(raw_root, selection["archive"], ARCHIVE_URL)
    write_selection(raw_root, selection)
    return dict(selection)
