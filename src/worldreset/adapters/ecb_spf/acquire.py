"""Capture the ECB SPF individual-replies zip and the round calendar, then write selection.json."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.ecb_spf.adapter import DATES_FILE, ZIP_FILE, selected_rounds

BASE = "https://www.ecb.europa.eu/stats/prices/indic/forecast/shared/files/"
URLS = {ZIP_FILE: BASE + ZIP_FILE, DATES_FILE: BASE + DATES_FILE}

# The sample in samples/ecb-spf/: rounds 2024Q3 and 2024Q4, between which the HICP and core
# HICP bin sets change, read from the whole zip (it holds every round since 1999Q1) and the
# round calendar.
SAMPLE: dict[str, Any] = {"start_round": "2024Q3", "end_round": "2024Q4"}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture both files once (they cover every round), then write selection.json. The ECB
    asks for no contact header; ``contact_email`` is unused."""
    del contact_email
    selected_rounds(dict(selection))
    for filename, url in URLS.items():
        capture_url(raw_root, filename, url)
    write_selection(raw_root, selection)
    return dict(selection)
