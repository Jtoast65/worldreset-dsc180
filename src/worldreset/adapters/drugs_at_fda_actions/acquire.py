"""Capture Drugs@FDA's zip, as the Wayback Machine's copies and today's file, and write selection.json.

FDA overwrites rows of the zip in place, so the old states exist only in the Archive's copies. The
zip is at ``OLD_URL`` until 2019-04 and at ``NEW_URL`` after that. For each URL the Archive's
listing from ``start_day`` to ``end_day`` is saved, and one copy of each change of content (one
digest) is captured as the Archive sent it. Each copy's entry also keeps ``seen_until``, the last
capture (a revisit included) before the content changed: the Adapter needs it to see that a row was
still missing from the file FDA served then. ``today`` names FDA's own download, captured now.

    {"start_day": "2017-01-01", "end_day": "2026-08-31",
     "today": "https://www.fda.gov/media/89850/download", "cut": ["205885", "210816"]}

``cut`` (the sample only) keeps just those application numbers in each saved copy.
The Archive refuses some cloud hosts: run a backfill where web.archive.org answers.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import (
    CapturedArtifact,
    capture_url,
    load_capture,
    record_capture,
    write_selection,
)
from worldreset.adapters.drugs_at_fda_actions.adapter import CORE, OPTIONAL
from worldreset.adapters.wayback import (
    capture_copy,
    capture_listing,
    copy_time,
    copy_url,
    first_of_each_content,
    read_copy,
    read_listing,
)

OLD_URL = "https://www.fda.gov/downloads/Drugs/InformationOnDrugs/UCM527389.zip"
NEW_URL = "https://www.fda.gov/media/89850/download"
NAME = "drugsatfda.zip"
# Tables with a row per application or submission, and the column holding ApplNo: a cut keeps the
# rows of the chosen applications. The other tables read are lookups, kept whole.
APPL_COLUMN = {"Applications": 0, "Products": 0, "Submissions": 0, "SubmissionPropertyType": 0,
               "Join_Submission_ActionTypes_Lookup": 2}

# The sample in samples/drugs-at-fda-actions/: the Archive's copy of 2017-10-31 (the zip FDA built
# on 2017-10-24) and today's file, cut to two applications. ANDA 205885 is a tentative approval
# in the first and a full approval (2019-03-29) in the second; ANDA 210816's AP date moved from
# 2017-10-20 back to 2017-08-22.
SAMPLE: dict[str, Any] = {"start_day": "2017-10-31", "end_day": "2017-10-31", "today": NEW_URL,
                          "cut": ["205885", "210816"]}


def _whole_zip(body: bytes) -> bool:
    """Check ZIP integrity and the presence of every core table."""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            return archive.testzip() is None and all(f"{name}.txt" in archive.namelist() for name in CORE)
    except zipfile.BadZipFile:
        return False


def _stamp(url: str) -> str:
    return f"{copy_time(url):%Y%m%d%H%M%S}"


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save the listings and one copy per change of content, list them in the selection
    (``copies``, and ``unserved`` for a capture the Archive would not serve as listed), and write
    it. A rerun reuses every saved file. ``contact_email`` is unused: the Archive asks for none."""
    del contact_email
    root = Path(raw_root)
    chosen = dict(selection)
    start, end = chosen["start_day"].replace("-", ""), chosen["end_day"].replace("-", "")
    keep = set(chosen.get("cut", []))
    copies: list[dict[str, str]] = []
    listings: list[str] = []
    unserved: list[str] = []
    for label, url in (("old", OLD_URL), ("new", NEW_URL)):
        listing = capture_listing(root, url, f"wayback/cdx-{label}-{start}-{end}.json", start=start, end=end)
        listings.append(listing)
        rows = read_listing(root / listing)
        firsts = first_of_each_content(rows)
        for index, row in enumerate(firsts):
            following = firsts[index + 1] if index + 1 < len(firsts) else None
            copy = capture_copy(root, row.original or url, row.timestamp, NAME,
                                digest=row.digest, complete=_whole_zip)
            if copy is None:
                unserved.append(copy_url(row.timestamp, row.original or url))
                continue
            filename = _cut(root, copy, keep) if keep else copy.locator
            # The last capture of the same content before the next change: the file FDA still served.
            # (The Archive may serve a capture other than the listed one; that one counts too.)
            stamp = _stamp(copy.url)
            seen_until = max(stamp, *(other.timestamp for other in rows if other.digest == row.digest
                                      and other.statuscode in ("200", "-") and row.timestamp <= other.timestamp
                                      and (following is None or other.timestamp < following.timestamp)))
            copies.append({"filename": filename, "stamp": stamp, "seen_until": seen_until})
    if chosen.get("today"):
        # FDA's own file: its time is the timestamp inside it, so the download time dates nothing.
        today = capture_url(root, f"today/{NAME}", chosen["today"], timeout=300.0, max_bytes=256 * 1024 * 1024)
        headers = json.dumps({"content-type": today.content_type or "application/zip"}).encode()
        record_capture(root, f"today/{NAME}.headers.json", today.requested_url, headers,
                       captured_at=today.captured_at, content_type="application/json", final_url=today.url)
        filename = _cut(root, today, keep) if keep else today.locator
        downloaded = f"{today.captured_at:%Y%m%d%H%M%S}"
        copies.append({"filename": filename, "stamp": downloaded, "seen_until": downloaded})
    chosen.update(listings=listings, copies=sorted(copies, key=lambda c: c["stamp"]), unserved=unserved)
    write_selection(root, chosen)
    return chosen


def _cut(root: Path, copy: CapturedArtifact, keep: set[str]) -> str:
    """Save ``copy`` cut to the applications in ``keep`` as ``cut/...``; return its name.

    Every table that lists applications or submissions keeps the rows of those applications; the
    lookups stay whole; the other tables are dropped. Each file keeps its timestamp, the zip's own
    time. The cut's URL is the copy's plus ``#cut=<applications>``; it reads as the copy does."""
    name = copy.locator.replace("wayback/", "cut/", 1) if copy.locator.startswith("wayback/") else f"cut/{copy.locator}"
    body = read_copy(lambda filename: load_capture(root, filename), copy.locator)
    source = zipfile.ZipFile(io.BytesIO(body))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            table = info.filename.removesuffix(".txt")
            if table not in (*CORE, *OPTIONAL):
                continue
            data = source.read(info)
            if table in APPL_COLUMN:
                column = APPL_COLUMN[table]
                lines = data.splitlines(keepends=True)
                data = b"".join([lines[0], *(line for line in lines[1:]
                                             if line.split(b"\t")[column].decode("latin-1").strip() in keep)])
            target.writestr(zipfile.ZipInfo(info.filename, date_time=info.date_time), data)
    marked = f"{copy.url}#cut={','.join(sorted(keep))}"
    cut = out.getvalue()
    record_capture(root, name, copy.requested_url, cut, captured_at=copy.captured_at,
                   content_type=copy.content_type, final_url=marked)
    headers = {"content-type": copy.content_type or "application/zip"}
    record_capture(root, f"{name}.headers.json", copy.requested_url,
                   json.dumps(headers, indent=1, sort_keys=True).encode() + b"\n",
                   captured_at=copy.captured_at, content_type="application/json", final_url=marked)
    if not _whole_zip(cut):
        raise ValueError(f"the cut of {copy.locator} does not read as a Drugs@FDA zip")
    return name
