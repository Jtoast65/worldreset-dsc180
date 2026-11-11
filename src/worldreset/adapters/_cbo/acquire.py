"""Capture CBO projection workbooks from the Wayback Machine; write selection.json (both Sources).

For each file the selection names, the CDX listing gives every capture of its original URL; each
is fetched (``wayback.capture_copy``) until the first complete one, then the later ones whose
digest differs, so later values can be compared. ``data_page`` (a Wayback timestamp) also saves
that copy of CBO's budget-economic-data page, the source of the original URLs.

A selection names the files with their URL and report (``archive`` module docstring), or
``reports`` for files the data page copy lists:

    {"family": "51118", "data_page": "20190915000000",
     "files": [{"vintage": "2019-08", "url": "...", "report": {"title": "...", "day": "2019-08-21"}}],
     "start": "20170101", "end": "20261231"}

Run where web.archive.org answers (it refuses cloud hosts):

    uv run python scripts/acquire-samples.py --source cbo-projections-archive-budget --raw-root samples
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._cbo import DATA_PAGE_URL
from worldreset.adapters._cbo.wayback import capture_copy, list_copies
from worldreset.adapters.capture import write_selection

DATA_PAGE_FILE = "budget-economic-data.html"


def file_name(family: str, vintage: str) -> str:
    return f"{family}-{vintage}.xlsx"


def acquire_family(raw_root: Path, selection: Mapping[str, Any], family: str, *,
                   contact_email: str | None = None) -> dict[str, Any]:
    del contact_email                    # the Archive needs no contact header
    chosen = dict(selection)
    start, end = chosen.get("start", "20170101"), chosen.get("end", "20261231")
    if chosen.get("data_page"):
        chosen["data_page"] = capture_copy(raw_root, DATA_PAGE_URL, chosen["data_page"], DATA_PAGE_FILE, "html")
    files = []
    for entry in chosen["files"]:
        name = file_name(family, entry["vintage"])
        stamps = entry.get("timestamps") or list_copies(entry["url"], start=start, end=end)
        copies: list[str] = []
        for stamp in stamps:             # one per run of equal digest, oldest first
            saved = capture_copy(raw_root, entry["url"], stamp, name, "xlsx")
            if saved is not None:
                copies.append(saved)
            if copies and entry.get("first_only"):
                break
        files.append({key: value for key, value in entry.items() if key != "timestamps"} | {"copies": copies})
    chosen["files"] = files
    write_selection(raw_root, chosen)
    return chosen
