"""Capture the ECB SPF replies zip, the round calendar and the Archive's copies of the zip from the
selection's first round on; then write selection.json."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.ecb_spf.adapter import (
    ARCHIVED_URL,
    ARCHIVED_ZIP,
    BASE,
    DATES_FILE,
    ZIP_FILE,
    round_key,
    selected_rounds,
)
from worldreset.adapters.wayback import (
    capture_copy,
    capture_listing,
    first_of_each_content,
    read_listing,
)

URLS = {ZIP_FILE: BASE + ZIP_FILE, DATES_FILE: BASE + DATES_FILE}

# The sample in samples/ecb-spf/: rounds 2024Q3 and 2024Q4, between which the HICP and core
# HICP bin sets change, read from the whole zip (it holds every round since 1999Q1) and the
# round calendar. The Archive holds no copy of the zip from 2024 on, so its listing is empty.
SAMPLE: dict[str, Any] = {"start_round": "2024Q3", "end_round": "2024Q4"}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture both files once (they cover every round), then the Archive's listing of the older
    zip from the start of the first selected round's quarter (its results day falls in it) to
    today, and every distinct copy in it, through ``worldreset.adapters.wayback``. The listing
    and the copies served whole are written into the selection as ``listing`` and ``copies``; a
    copy the Archive refuses or cuts is left out, and the Adapter gives the rounds that depend on
    it a Gap. The ECB asks for no contact header; ``contact_email`` is unused."""
    del contact_email
    chosen = dict(selection)
    selected_rounds(chosen)
    for filename, url in URLS.items():
        capture_url(raw_root, filename, url)
    year, quarter = round_key(chosen["start_round"])
    start, end = f"{year}{3 * quarter - 2:02d}01", f"{datetime.now(UTC):%Y%m%d}"
    chosen["listing"] = capture_listing(raw_root, ARCHIVED_URL,
                                        f"wayback/cdx-{ARCHIVED_ZIP}-{start}-{end}.json",
                                        start=start, end=end)
    copies: list[str] = []
    for row in first_of_each_content(read_listing(Path(raw_root) / chosen["listing"])):
        # An exact listing of one URL: every row is a copy of it (some rows name it http://).
        copy = capture_copy(raw_root, ARCHIVED_URL, row.timestamp, ARCHIVED_ZIP, digest=row.digest,
                            complete=_opens)
        if copy is not None and copy.locator not in copies:
            copies.append(copy.locator)
    chosen["copies"] = copies
    write_selection(raw_root, chosen)
    return chosen


def _opens(body: bytes) -> bool:
    """The copy opens as a zip. A body the crawler cut has lost the zip's directory, which sits
    at its end."""
    try:
        zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile:
        return False
    return True
