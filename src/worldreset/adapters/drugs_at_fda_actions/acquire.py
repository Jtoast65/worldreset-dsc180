"""Capture Drugs @ FDA- Applications & Submissions's Raw captures for a selection and write its selection.json."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, contact_headers, write_selection  # noqa: F401

# The selection of the small sample in samples/drugs-at-fda-actions/: what scripts/acquire-samples.py
# captures by default. The full backfill runs acquire() with a selection for 2017-01..2026-08,
# so put the time range in the selection (for example "start_day" and "end_day").
SAMPLE: dict[str, Any] = {}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Fetch the exact upstream files ``selection`` names, whatever its time range, with
    capture_url(raw_root, filename, url), then write_selection(raw_root, selection) and return
    it. Use contact_headers(contact_email) when the provider asks for a contact-bearing
    User-Agent."""
    raise NotImplementedError("capture the files the selection names, then write_selection(raw_root, selection)")
