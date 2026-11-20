"""Capture the ECB's monetary policy releases for a selection and write its selection.json.

The listing is the ECB publications database (foedb). Its path holds a version and a hash that
change on every rebuild of the site, and the old path then answers 404. So each run reads
``versions.json`` afresh, saved under a name of its own (``listing/versions-<UTC time>Z.json``), then
every chunk of the database it names, under ``listing/<version>-<hash>/``. It keeps the type-92
releases and the releases of ``DOCUMENT_ONLY`` (the 2022-06-15 statement is filed as type 1) whose
page name holds a day inside the selection, and captures each one's page under ``pages/``. The
Adapter decides which releases become Records.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.ecb_decisions.adapter import (
    BASE_URL,
    DECISION_TYPE,
    DOCUMENT_ONLY,
    decision_day,
)

DATABASE = BASE_URL + "/foedb/dbs/foedb/publications.en"

# The sample in samples/ecb-decisions/: the PEPP release (2020-03-18), the last 13:45 decision
# (2022-06-09), the first 14:15 one (2022-07-21) and 2024-09-12 (the DFR in one sentence, MRO and
# MLF in a second "respectively" sentence). ``days`` keeps only those days' releases.
SAMPLE: dict[str, Any] = {"start_day": "2020-03-18", "end_day": "2024-09-12",
                          "days": ["2020-03-18", "2022-06-09", "2022-07-21", "2024-09-12"]}


def _releases(raw_root: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    # A new file each run: capture_url reuses a file already saved, and a reused versions.json
    # would point at a database path the ECB has since removed.
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    versions = capture_url(raw_root, f"listing/versions-{stamp}.json", DATABASE + "/versions.json")
    newest = json.loads(versions.path.read_text())[0]
    base = f"{DATABASE}/{newest['version']}/{newest['hash']}"
    folder = f"listing/{newest['version']}-{newest['hash']}"
    meta = capture_url(raw_root, f"{folder}/metadata.json", base + "/metadata.json")
    metadata = json.loads(meta.path.read_text())
    # A chunk is one flat list, ``len(header)`` values per release in the header's order; the
    # fields are read by their header names, so a reordered header reads the same.
    header = metadata["header"]
    chunks = -(-int(metadata["total_records"]) // int(metadata["chunk_size"]))
    rows: list[dict[str, Any]] = []
    for number in range(chunks):
        chunk = capture_url(raw_root, f"{folder}/chunk_{number}.json",
                            f"{base}/data/0/chunk_{number}.json")
        values = json.loads(chunk.path.read_text())     # an HTML error page fails here
        rows += [dict(zip(header, values[k:k + len(header)], strict=True))
                 for k in range(0, len(values), len(header))]
    if len(rows) != int(metadata["total_records"]):
        raise ValueError("the listing's chunks do not add up to total_records")
    releases = []
    for row in rows:
        path = row["documentTypes"][0]      # the English page; every listed release has one
        stem = Path(path).name.split("~")[0].removesuffix(".en.html")
        if row["type"] != DECISION_TYPE and stem not in DOCUMENT_ONLY:
            continue
        releases.append({"id": row["id"], "pub_timestamp": row["pub_timestamp"], "type": row["type"],
                         "title": row["publicationProperties"]["Title"], "path": path,
                         "filename": "pages/" + Path(path).name})
    return {"url": base, "version": newest["version"]}, releases


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Read the listing, capture each selected release's page and write selection.json. The ECB
    asks for no contact header; ``contact_email`` is unused."""
    del contact_email
    raw_root = Path(raw_root)
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    only = set(selection.get("days", []))
    listing, releases = _releases(raw_root)
    chosen = []
    for release in sorted(releases, key=lambda item: (item["pub_timestamp"], item["id"])):
        # All 323 type-92 releases listed on 2026-11-13 have a day in their path (the year of the
        # /date/<year>/ folder, month and day in the name); one without would be a listing shape
        # we do not know, so decision_day raises, no skip.
        day = decision_day(release["path"])
        if start <= day <= end and (not only or day.isoformat() in only):
            capture_url(raw_root, release["filename"], BASE_URL + release["path"])
            chosen.append(release)
    result = {"start_day": start.isoformat(), "end_day": end.isoformat(),
              **({"days": sorted(only)} if only else {}), "listing": listing, "releases": chosen}
    write_selection(raw_root, result)
    return result
