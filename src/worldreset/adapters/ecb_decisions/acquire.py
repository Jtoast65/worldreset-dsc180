"""Capture the ECB's monetary policy releases for a selection and write its selection.json.

The listing is the ECB publications database (foedb). Its path holds a version and a hash that
change on every rebuild of the site, so each run reads ``versions.json`` first, then every chunk
of the database, and keeps the type-92 releases (monetary policy decisions) and the releases of
``DOCUMENT_ONLY`` (the 2022-06-15 statement is filed as type 1) whose page names a day inside the
selection. The listing chunks are captured under ``listing/<version>/``; each release's page
under ``pages/`` (only the decisions and ``DOCUMENT_ONLY``; other listed releases are kept
in the selection unfetched). The Adapter decides which releases become Records.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.ecb_decisions.adapter import (
    BASE_URL,
    DECISION_TITLE,
    DECISION_TYPE,
    DOCUMENT_ONLY,
    decision_day,
)

DATABASE = BASE_URL + "/foedb/dbs/foedb/publications.en"
FIELDS = 13          # values per release in a chunk, in the order of metadata.json's "header"

# The sample in samples/ecb-decisions/: the PEPP release (2020-03-18), the last 13:45 decision
# (2022-06-09), the first 14:15 one (2022-07-21) and 2024-09-12 (the DFR in one sentence, MRO and
# MLF in a second "respectively" sentence). ``days`` keeps only those days' releases.
SAMPLE: dict[str, Any] = {"start_day": "2020-03-18", "end_day": "2024-09-12",
                          "days": ["2020-03-18", "2022-06-09", "2022-07-21", "2024-09-12"]}


def _releases(raw_root: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    versions = capture_url(raw_root, "listing/versions.json", DATABASE + "/versions.json")
    newest = json.loads(versions.path.read_text())[0]
    base = f"{DATABASE}/{newest['version']}/{newest['hash']}"
    folder = f"listing/{newest['version']}-{newest['hash']}"
    meta = capture_url(raw_root, f"{folder}/metadata.json", base + "/metadata.json")
    metadata = json.loads(meta.path.read_text())
    if metadata["header"][:5] != ["id", "pub_timestamp", "year", "issue_number", "type"]:
        raise ValueError("the publications database changed its header")
    chunks = -(-int(metadata["total_records"]) // int(metadata["chunk_size"]))
    rows: list[list[Any]] = []
    for number in range(chunks):
        chunk = capture_url(raw_root, f"{folder}/chunk_{number}.json",
                            f"{base}/data/0/chunk_{number}.json")
        values = json.loads(chunk.path.read_text())     # an HTML error page fails here
        rows += [values[k:k + FIELDS] for k in range(0, len(values), FIELDS)]
    if len(rows) != int(metadata["total_records"]):
        raise ValueError("the listing's chunks do not add up to total_records")
    releases = []
    for row in rows:
        paths = row[9] or []
        if not paths:
            continue
        stem = Path(paths[0]).name.split("~")[0].removesuffix(".en.html")
        if row[4] != DECISION_TYPE and stem not in DOCUMENT_ONLY:
            continue
        releases.append({"id": row[0], "pub_timestamp": row[1], "type": row[4],
                         "title": (row[10] or {}).get("Title", ""), "path": paths[0],
                         "filename": "pages/" + Path(paths[0]).name})
    return {"url": base, "version": newest["version"]}, releases


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Read the listing, capture each selected release's page and write selection.json. The ECB
    asks for no contact header; ``contact_email`` is unused."""
    del contact_email
    raw_root = Path(raw_root)
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    only = set(selection.get("days") or [])
    listing, releases = _releases(raw_root)
    chosen = []
    for release in sorted(releases, key=lambda item: (item["pub_timestamp"], item["id"])):
        try:
            day = decision_day(Path(release["path"]).name)
        except ValueError:
            continue
        if start <= day <= end and (not only or day.isoformat() in only):
            # Listed, but only pages the Adapter reads are fetched: the other type-92 releases
            # (collateral, liquidity lines) are raw-only rows there.
            stem = Path(release["path"]).name.split("~")[0].removesuffix(".en.html")
            if release["title"].strip().lower() == DECISION_TITLE or stem in DOCUMENT_ONLY:
                capture_url(raw_root, release["filename"], BASE_URL + release["path"])
            chosen.append(release)
    result = {"start_day": start.isoformat(), "end_day": end.isoformat(),
              **({"days": sorted(only)} if only else {}), "listing": listing, "releases": chosen}
    write_selection(raw_root, result)
    return result
