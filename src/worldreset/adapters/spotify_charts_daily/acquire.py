"""Capture Spotify's daily charts: Kaggle's zip and the Wayback copies of kworb's daily pages,
then write selection.json (see README.md)."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from worldreset.adapters.capture import (
    load_capture,
    load_listed_capture,
    record_capture,
    write_selection,
)
from worldreset.adapters.spotify_charts_daily.adapter import (
    KAGGLE_HEADER,
    KAGGLE_LAST_DAY,
    KAGGLE_MANIFEST,
    KAGGLE_MEMBER,
    KAGGLE_URL,
    Window,
    kaggle_rows,
    kworb_url,
    parse_window,
)
from worldreset.adapters.wayback import (
    capture_copy,
    capture_listing,
    copy_url,
    first_of_each_content,
    read_listing,
)

KAGGLE_FILE = "kaggle/charts.zip"
# Kaggle's response headers that identify the zip it served (Google Storage's own md5 among them).
KAGGLE_IDENTITY = ("last-modified", "etag", "x-goog-generation", "x-goog-hash", "content-length",
                   "content-type")
# A kworb page shows only the latest chart, and kworb replaces it about a day after Spotify
# prints the next one; the latest copy seen still showing a chart was taken 3 days after its
# chart date (2024-03-16 00:02 UTC showed 2024-03-13). So the copies listed run this many days
# past the window's last day.
KWORB_LAG_DAYS = 4

# The sample in samples/spotify-charts-daily/: Kaggle's rows for global and United States, both
# charts, 2021-12-18..21 (a cut of the zip), and kworb's one copy of those days. Global Top 200
# ends in Kaggle on 2021-12-20, so 2021-12-21 is a Gap; the US Top 200 of 2021-12-18 opens at the
# kworb copy of 2021-12-19 23:53:15, minutes before Kaggle's end of the next day.
SAMPLE: dict[str, Any] = {"start_day": "2021-12-18", "end_day": "2021-12-21",
                          "regions": ["global", "us"], "charts": ["top200", "viral50"],
                          "filter": True}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture what the selection names and write selection.json.

    ``start_day``, ``end_day``, ``regions`` and ``charts`` as the Adapter reads them. A window
    that starts by 2021-12-31 keeps Kaggle's zip (``capture_kaggle``; with ``"filter": true``
    only the rows the window selects). For the Top 200, the Archive's listing of kworb's page of
    each region from ``start_day`` to ``KWORB_LAG_DAYS`` past ``end_day`` is saved, and the first
    capture of each new content is saved as a copy; the selection lists the listings
    (``listings``), the copies (``copies``) and the captures the Archive would not serve whole
    (``unserved``). A rerun reuses every saved file. ``contact_email`` is unused: neither Kaggle
    nor the Archive asks for one.
    """
    del contact_email
    root = Path(raw_root)
    chosen = dict(selection)
    filtering = bool(chosen.pop("filter", False))
    window = parse_window(chosen)
    if window.start <= KAGGLE_LAST_DAY:
        chosen["kaggle"] = capture_kaggle(root, window if filtering else None)
    chosen["listings"], chosen["copies"], chosen["unserved"] = [], [], []
    if "top200" in window.charts:
        first = f"{window.start:%Y%m%d}"
        last = f"{window.end + timedelta(days=KWORB_LAG_DAYS):%Y%m%d}"
        for region in window.regions:
            url = kworb_url(region)
            listing = capture_listing(root, url, f"wayback/cdx-kworb-{region}-{first}-{last}.json",
                                      start=first, end=last)
            chosen["listings"].append(listing)
            for row in first_of_each_content(read_listing(root / listing)):
                copy = capture_copy(root, url, row.timestamp, f"kworb-{region}.html", digest=row.digest,
                                    complete=lambda body: body.rstrip().endswith(b"</html>"))
                if copy is None:
                    chosen["unserved"].append(copy_url(row.timestamp, url))
                else:
                    chosen["copies"].append(copy.locator)
    write_selection(root, chosen)
    return chosen


def capture_kaggle(raw_root: Path, cut: Window | None) -> str:
    """Download Kaggle's zip once, keep it as ``kaggle/charts.zip`` (whole, or with ``cut`` only
    the rows that window selects) and list it in ``KAGGLE_MANIFEST``; return that name.

    A rerun reuses the kept zip without downloading; a cut other than the kept one raises.
    """
    root = Path(raw_root)
    url = KAGGLE_URL if cut is None else f"{KAGGLE_URL}#filtered={cut_name(cut)}"
    if (root / KAGGLE_MANIFEST).exists():
        listed = load_capture(root, KAGGLE_MANIFEST)
        manifest = json.loads(listed.path.read_bytes())
        if manifest["url"] != url:
            raise FileExistsError(f"{KAGGLE_FILE} holds {manifest['url']}, not {url}")
        load_listed_capture(root, manifest["path"], url=manifest["url"], sha256=manifest["sha256"],
                            size=manifest["bytes"], captured_at=listed.captured_at)
        return KAGGLE_MANIFEST
    (root / KAGGLE_FILE).parent.mkdir(parents=True, exist_ok=True)
    # The zip is 991 MB: streamed to disk next to where it is kept, never held in memory.
    with tempfile.TemporaryDirectory(dir=root / "kaggle") as scratch:
        download = Path(scratch) / "charts.zip"
        with (httpx.Client(timeout=600.0, follow_redirects=True,
                           headers={"User-Agent": "WorldReset-research/0.1 (source archive capture)"}) as client,
              client.stream("GET", KAGGLE_URL) as response):
            response.raise_for_status()
            with download.open("wb") as stream:
                for chunk in response.iter_raw():
                    stream.write(chunk)
            headers = {name: ", ".join(response.headers.get_list(name)) for name in KAGGLE_IDENTITY}
        keep_kaggle(root, download, headers, datetime.now(UTC), cut)
    return KAGGLE_MANIFEST


def keep_kaggle(raw_root: Path, download: Path, headers: Mapping[str, str], finished: datetime,
                cut: Window | None) -> None:
    """Keep the zip downloaded to ``download`` (moved, or cut to ``cut``'s rows) as
    ``kaggle/charts.zip`` and record ``KAGGLE_MANIFEST``: its URL, checksum and size, and Kaggle's
    identity ``headers``, captured at ``finished``.

    Refuses a download whose MD5 is not the one Google Storage sent in ``x-goog-hash`` (a
    transfer cut short).
    """
    root = Path(raw_root)
    md5 = hashlib.md5(usedforsecurity=False)
    with download.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            md5.update(block)
    (sent,) = re.findall(r"md5=([A-Za-z0-9+/=]+)", headers["x-goog-hash"])
    if base64.b64encode(md5.digest()).decode() != sent:
        raise ValueError(f"Kaggle zip MD5 differs from x-goog-hash md5={sent}: transfer cut short")
    target = root / KAGGLE_FILE
    if cut is None:
        os.replace(download, target)
    else:
        target.write_bytes(_cut_zip(download, cut))
    digest, size = hashlib.sha256(), 0
    with target.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
            size += len(block)
    manifest = {"path": KAGGLE_FILE, "member": KAGGLE_MEMBER,
                "url": KAGGLE_URL if cut is None else f"{KAGGLE_URL}#filtered={cut_name(cut)}",
                "sha256": digest.hexdigest(), "bytes": size, "kaggle_response": dict(headers)}
    record_capture(root, KAGGLE_MANIFEST, KAGGLE_URL,
                   json.dumps(manifest, indent=1, sort_keys=True).encode() + b"\n",
                   captured_at=finished, content_type="application/json")


def cut_name(window: Window) -> str:
    """The cut a filtered zip holds, as its URL fragment states it."""
    return (f"regions={','.join(window.regions)};charts={','.join(window.charts)};"
            f"days={window.start}..{min(window.end, KAGGLE_LAST_DAY)}")


def _cut_zip(source: Path, window: Window) -> bytes:
    """A zip holding ``charts.csv`` with its header and only the rows ``window`` selects, each row
    written as the original writes it (minimal quoting, ``\\n``), under the member's own date."""
    with zipfile.ZipFile(source) as archive, archive.open(KAGGLE_MEMBER) as member:
        stamp = archive.getinfo(KAGGLE_MEMBER).date_time
        text = io.StringIO()
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(KAGGLE_HEADER)
        writer.writerows(kaggle_rows(member, window))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        target.writestr(zipfile.ZipInfo(KAGGLE_MEMBER, date_time=stamp), text.getvalue().encode(),
                        compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()
