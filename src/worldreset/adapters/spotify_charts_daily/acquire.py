"""Capture Spotify daily charts: a kworb page, or a Kaggle CSV cut per day (see README.md)."""

from __future__ import annotations

import csv
import io
import tempfile
import zipfile
from collections import OrderedDict
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from worldreset.adapters.capture import contact_headers, record_capture, write_selection

KAGGLE_URL = "https://www.kaggle.com/api/v1/datasets/download/dhruvildave/spotify-charts"
MAX_BYTES = 32 * 1024 * 1024
KAGGLE_MAX = 4_000_000_000
_OPEN_FILES = 32

# One global kworb page, and the next chart day with no capture. The 3.5 GB Kaggle zip is not
# part of this sample; a backfill sets kaggle_url and this module cuts it.
SAMPLE: dict[str, Any] = {
    "start_day": "2024-03-13",
    "end_day": "2024-03-14",
    "regions": ["global"],
    "charts": ["top200"],
    "captures": [
        {
            "route": "kworb",
            "filename": "kworb/global-20240316.html",
            "captured_at": "2024-03-16T00:02:24Z",
            "url": "https://web.archive.org/web/20240316000224id_/https://kworb.net/spotify/country/global_daily.html",
        },
    ],
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save the captures the selection names. A ``kaggle_url`` is cut into one CSV per day."""
    headers = contact_headers(contact_email)
    root = Path(raw_root)
    chosen = dict(selection)
    if selection.get("kaggle_url"):
        pieces = _kaggle(root, str(selection["kaggle_url"]), headers)
        chosen["captures"] = [*list(selection.get("captures") or []), *pieces]
    for item in chosen.get("captures") or []:
        if item.get("route") == "kaggle" and (root / item["filename"]).exists():
            continue
        if item.get("route") == "kaggle":
            continue
        record = _download(root, item["filename"], item["url"], headers)
        item["url"] = record.url
    write_selection(root, chosen)
    return chosen


def _download(root: Path, filename: str, url: str, headers: Mapping[str, str]) -> Any:
    from worldreset.adapters.capture import capture_url
    return capture_url(root, filename, url, headers=dict(headers), timeout=180, max_bytes=MAX_BYTES)


def _kaggle(root: Path, url: str, headers: Mapping[str, str]) -> list[dict[str, str]]:
    """Download the Kaggle zip and keep one CSV per chart date, region and chart."""
    with tempfile.TemporaryDirectory() as tmp:
        archive_path = Path(tmp) / "charts.zip"
        _stream(url, archive_path, headers, KAGGLE_MAX)
        with zipfile.ZipFile(archive_path) as archive:
            name = next(info.filename for info in archive.infolist() if info.filename.endswith(".csv"))
            with archive.open(name) as raw:
                return _split(root, io.TextIOWrapper(raw, encoding="utf-8"), url)


def _stream(url: str, dest: Path, headers: Mapping[str, str], limit: int) -> None:
    size = 0
    with (httpx.Client(timeout=600, follow_redirects=True, headers=dict(headers)) as client,
          client.stream("GET", url) as response):
        response.raise_for_status()
        with dest.open("wb") as stream:
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > limit:
                        raise ValueError(f"capture exceeds {limit} bytes: {url}")
                    stream.write(chunk)


def _split(root: Path, stream: io.TextIOBase, source: str) -> list[dict[str, str]]:
    reader = csv.reader(stream)
    header = next(reader, None)
    if not header:
        raise ValueError("kaggle csv has no header")
    index = {name.strip().lower(): position for position, name in enumerate(header)}
    open_files: OrderedDict[str, tuple[Path, Any]] = OrderedDict()
    paths: dict[str, Path] = {}
    scratch = root / "_kaggle_parts"
    scratch.mkdir(parents=True, exist_ok=True)
    try:
        for row in reader:
            filename = (f"kaggle/{row[index['region']].strip().lower()}-"
                        f"{row[index['chart']].strip().lower()}-{row[index['date']].strip()}.csv")
            handle = _part(scratch, filename, header, open_files)
            csv.writer(handle, lineterminator="\n").writerow(row)
            paths[filename] = scratch / filename
    finally:
        for handle in [item[1] for item in open_files.values()]:
            handle.close()
    saved = []
    captured = datetime.now(UTC)
    for filename, path in sorted(paths.items()):
        body = path.read_bytes()
        if len(body) > MAX_BYTES:
            raise ValueError(f"kaggle piece exceeds {MAX_BYTES} bytes: {filename}")
        piece = filename.removeprefix("kaggle/").removesuffix(".csv")
        record_capture(root, filename, f"{source}#piece={piece}", body,
                       captured_at=captured, content_type="text/csv")
        saved.append({"route": "kaggle", "filename": filename})
    return saved


def _part(scratch: Path, filename: str, header: list[str],
          open_files: OrderedDict[str, tuple[Path, Any]]) -> Any:
    if filename in open_files:
        open_files.move_to_end(filename)
        return open_files[filename][1]
    while len(open_files) >= _OPEN_FILES:
        _name, (_path, handle) = open_files.popitem(last=False)
        handle.close()
    path = scratch / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    handle = path.open("a", encoding="utf-8", newline="")
    if new:
        csv.writer(handle, lineterminator="\n").writerow(header)
    open_files[filename] = (path, handle)
    return handle
