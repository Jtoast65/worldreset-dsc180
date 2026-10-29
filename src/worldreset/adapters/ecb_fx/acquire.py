"""Capture the ECB euro reference rates history file for a selection and write its selection.json."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.ecb_fx.adapter import HISTORY_FILE, selected_days

URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"

# The sample in samples/ecb-fx/: the rate dates around the suspension of the rouble (last rate
# 2022-03-01), read from the history file (642 KB), which holds every rate date since 1999.
SAMPLE: dict[str, Any] = {"start_day": "2022-02-24", "end_day": "2022-03-04"}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the history file once (it covers any range), then write selection.json. The ECB
    asks for no contact header; ``contact_email`` is unused."""
    del contact_email
    selected_days(dict(selection))
    capture_url(raw_root, HISTORY_FILE, URL)
    write_selection(raw_root, selection)
    return dict(selection)
