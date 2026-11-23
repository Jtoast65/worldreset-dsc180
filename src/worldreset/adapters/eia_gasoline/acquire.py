"""Capture EIA's retail gasoline workbook (and its archived copies) and write selection.json."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters._eia.calendar import selected_days
from worldreset.adapters._eia.wayback import capture_copies
from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.wayback import capture_listing

ALL_SERIES = "pswrgvwall.xls"


def file_url(name: str) -> str:
    """``pswrgvwall.xls`` (every grade and area) or one data browser series workbook."""
    if name == ALL_SERIES:
        return "https://www.eia.gov/petroleum/gasdiesel/xls/pswrgvwall.xls"
    return f"https://www.eia.gov/dnav/pet/hist_xls/{name}"


# The sample in samples/eia-gasoline/: the U.S. regular gasoline series workbook (128 KB, the
# same layout as pswrgvwall.xls), weeks 2025-03-17..2025-06-02: the change to Tuesday releases on
# 2025-04-07 and Memorial Day 2025. No archived copy (web.archive.org refuses the cloud hosts the
# sample was made from), so every week's release day comes from the calendar.
SAMPLE: dict[str, Any] = {"file": "EMM_EPMR_PTE_NUS_DPGw.xls", "start_day": "2025-03-17",
                          "end_day": "2025-06-02"}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture today's workbook named by ``file``; with ``"wayback": true``, also the Archive's
    listing of every capture of it (revisits included) and every distinct archived copy, from
    the selection's start to a week after its end, written into the selection as ``listing``
    and ``copies``. ``contact_email`` is unused (EIA asks for none)."""
    del contact_email
    chosen = dict(selection)
    start, end = selected_days(chosen)
    url = file_url(chosen["file"])
    capture_url(raw_root, chosen["file"], url, max_bytes=64 * 1024 * 1024)
    if chosen.pop("wayback", False):
        first, last = start.strftime("%Y%m%d"), (end + timedelta(7)).strftime("%Y%m%d")
        chosen["listing"] = capture_listing(raw_root, url, f"wayback/cdx-{first}-{last}.json",
                                            start=first, end=last)
        chosen["copies"] = capture_copies(raw_root, url, chosen["file"], start=first, end=last)
    write_selection(raw_root, chosen)
    return chosen
