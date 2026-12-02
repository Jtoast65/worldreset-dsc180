"""Capture the BTOS workbooks of a selection and write its selection.json.

Today's files come from ``https://www.census.gov/hfp/btos/downloads/`` (the names the data
downloads page lists). Unless ``wayback`` is false (for a machine the Archive refuses), each
level file's Wayback listing is saved with one copy of each content it had (``first_of_each_content``):
they tell when each period first appeared and how its question was first printed. The
supplement's listing gives its first capture.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.census_btos.adapter import FILES, LEVELS
from worldreset.adapters.wayback import (
    capture_copy,
    capture_listing,
    first_of_each_content,
    read_listing,
)

BASE = "https://www.census.gov/hfp/btos/downloads/"
CORE = "AI Core Questions.xlsx"
SUPPLEMENT = "AI_Supplement_Table_2026.xlsx"

# The sample in samples/census-btos/ (Xinyue, 2026-11-28): National.xlsx and AI Core
# Questions.xlsx, periods 202319 (first AI period), 202520 (last of the original wording) and
# 202524 (first of the updated wording).
SAMPLE: dict[str, Any] = {"periods": ["202319", "202520", "202524"], "levels": ["national"],
                          "supplement": False}
BACKFILL: dict[str, Any] = {"periods": None, "levels": list(LEVELS), "supplement": True}


def _url(name: str) -> str:
    return BASE + quote(name)


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture today's workbooks and, unless ``wayback`` is false, the Wayback listings and
    copies; then write selection.json. The Census Bureau asks for no contact header."""
    del contact_email
    raw_root = Path(raw_root)
    levels = list(selection.get("levels", LEVELS))
    wayback = selection.get("wayback", True)
    files: dict[str, str | None] = {}
    for key, name in [("ai_core", CORE), ("national", FILES["national"]),
                      *[(level, FILES[level]) for level in levels if level != "national"],
                      *([("supplement", SUPPLEMENT)] if selection.get("supplement") else [])]:
        files[key] = capture_url(raw_root, f"files/{name}", _url(name), timeout=300.0).locator
    copies: dict[str, Any] = {}
    supplement_listing = None
    if wayback:
        for level in levels:
            name = FILES[level]
            listing = capture_listing(raw_root, _url(name), f"wayback-listings/{name}.json",
                                      start="20230901", end="20271231")
            saved: dict[str, str] = {}
            for row in first_of_each_content(read_listing(raw_root / listing)):
                copy = capture_copy(raw_root, _url(name), row.timestamp, name, digest=row.digest)
                if copy is not None:
                    saved[row.digest] = copy.locator
            copies[level] = {"listing": listing, "copies": saved}
        if selection.get("supplement"):
            supplement_listing = capture_listing(raw_root, _url(SUPPLEMENT),
                                                 f"wayback-listings/{SUPPLEMENT}.json",
                                                 start="20250101", end="20271231")
    result = {"periods": selection.get("periods"), "levels": levels, "files": files,
              "copies": copies, "supplement_listing": supplement_listing,
              **({"wayback": False} if not wayback else {})}
    write_selection(raw_root, result)
    return result
