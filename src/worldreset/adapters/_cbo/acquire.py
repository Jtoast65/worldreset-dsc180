"""Capture CBO projection workbooks from the Wayback Machine; write selection.json (both Sources).

For each file the selection names, the CDX listing gives every capture of its original URL; each
is fetched (``wayback.capture_copy``) until the first complete one, then the later ones whose
digest differs, so later values can be compared. ``data_page`` (a Wayback timestamp) also saves
that copy of CBO's budget-economic-data page, the source of the original URLs.

A selection names the files with their URL and report (``archive`` module docstring), or
``reports`` for files the data page copy lists:

    {"family": "51118", "data_page": "20191001",
     "files": [{"vintage": "2019-08", "report": {"title": "...", "day": "2019-08-21"},
                "timestamps": ["20190903135617", "20190930185047"]}],
     "start": "20170101", "end": "20261231"}

A file without ``url`` takes the one URL the data page copy links for it; ``timestamps`` pins the
copies (else every capture with a new digest); ``first_only`` stops after the first complete copy.

Run where web.archive.org answers (it refuses cloud hosts):

    uv run python scripts/acquire-samples.py --source cbo-projections-archive-budget --raw-root samples
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._cbo import DATA_PAGE_URL
from worldreset.adapters._cbo.wayback import capture_copy, data_page_files, list_copies
from worldreset.adapters.capture import write_selection

DATA_PAGE_FILE = "budget-economic-data.html"


def file_name(family: str, vintage: str) -> str:
    return f"{family}-{vintage}.xlsx"


def data_page(raw_root: Path, when: str) -> str:
    """The first complete copy of the budget-economic-data page from ``when`` (a Wayback
    timestamp, or a YYYYMMDD day to search from)."""
    stamps = [when] if len(when) == 14 else list_copies(DATA_PAGE_URL, start=when, end="20261231")
    for stamp in stamps:
        saved = capture_copy(raw_root, DATA_PAGE_URL, stamp, DATA_PAGE_FILE, "html")
        if saved is not None:
            return saved
    raise SystemExit(f"no complete copy of {DATA_PAGE_URL} from {when}")


def acquire_family(raw_root: Path, selection: Mapping[str, Any], family: str, *,
                   contact_email: str | None = None) -> dict[str, Any]:
    del contact_email                    # the Archive needs no contact header
    chosen = dict(selection)
    start, end = chosen.get("start", "20170101"), chosen.get("end", "20261231")
    listed: list[str] = []
    if chosen.get("data_page"):
        chosen["data_page"] = data_page(raw_root, chosen["data_page"])
        listed = data_page_files((Path(raw_root) / chosen["data_page"]).read_text(errors="replace"))
    files = []
    for entry in chosen["files"]:
        name = file_name(family, entry["vintage"])
        if not entry.get("url"):        # the URL the data page copy links for this file
            matching = [url for url in listed if f"{family}-{entry['vintage']}" in url]
            if len(matching) != 1:
                raise SystemExit(f"data page copy links {len(matching)} files for {family}-{entry['vintage']}; "
                                 "name its url in the selection")
            entry = dict(entry) | {"url": matching[0]}
        stamps = entry.get("timestamps") or list_copies(entry["url"], start=start, end=end)
        copies: list[str] = []
        for stamp in stamps:             # one per run of equal digest, oldest first
            saved = capture_copy(raw_root, entry["url"], stamp, name, "xlsx")
            if saved is not None:
                copies.append(saved)
            if copies and entry.get("first_only"):
                break
        files.append(dict(entry) | {"copies": copies})
    chosen["files"] = files
    write_selection(raw_root, chosen)
    return chosen
