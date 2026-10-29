"""Capture Netflix Top 10 TSV snapshots and optional Top 10 pages (see README.md).

A snapshot URL is downloaded whole (the countries file is about 33 MB; ``max_bytes`` allows it)
and saved as the rows of the selection's weeks and countries. The full backfill omits those
filters and keeps every row.
"""

from __future__ import annotations

import csv
import gzip
import io
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from worldreset.adapters.capture import contact_headers, record_capture, write_selection

MAX_BYTES = 40_000_000
_ATTEMPTS = 5
_PAUSE = 2.0

# Launch copy (Bloodshot at 5,590,000 hours), the 2021-12-08 copy that revises it to 5,600,000,
# the views-start week captured the next day, and a week whose Tuesday falls in Pacific DST.
SAMPLE: dict[str, Any] = {
    "weeks": ["2021-10-31", "2023-06-18", "2024-03-10"],
    "countries": ["US"],
    "snapshots": [
        {"series": "global", "captured_at": "2021-11-16T22:24:32Z",
         "filename": "global/20211116222432.tsv",
         "url": "https://web.archive.org/web/20211116222432id_/https://top10.netflix.com/data/all-weeks-global.tsv"},
        {"series": "global", "captured_at": "2021-12-08T04:33:57Z",
         "filename": "global/20211208043357.tsv",
         "url": "https://web.archive.org/web/20211208043357id_/https://top10.netflix.com/data/all-weeks-global.tsv"},
        {"series": "global", "captured_at": "2023-06-21T07:40:03Z",
         "filename": "global/20230621074003.tsv",
         "url": "https://web.archive.org/web/20230621074003id_/https://www.netflix.com/tudum/top10/data/all-weeks-global.tsv"},
        {"series": "global", "captured_at": "2024-03-19T20:18:20Z",
         "filename": "global/20240319201820.tsv",
         "url": "https://web.archive.org/web/20240319201820id_/https://www.netflix.com/tudum/top10/data/all-weeks-global.tsv"},
        {"series": "countries", "captured_at": "2024-03-19T20:18:19Z",
         "filename": "countries/20240319201819.tsv",
         "url": "https://web.archive.org/web/20240319201819id_/https://www.netflix.com/tudum/top10/data/all-weeks-countries.tsv"},
    ],
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save each snapshot the selection names, cut to its weeks and countries, and write selection.json."""
    headers = contact_headers(contact_email)
    root = Path(raw_root)
    weeks = set(selection["weeks"]) if selection.get("weeks") else None
    countries = set(selection["countries"]) if selection.get("countries") else None
    written = []
    for item in selection.get("snapshots") or []:
        _snapshot(root, item, weeks, countries, headers)
        written.append({"series": item.get("series", "global"), "filename": item["filename"],
                        "captured_at": item["captured_at"], "url": _marked(item, weeks, countries)})
    for item in selection.get("pages") or []:
        _page(root, item, headers)
        written.append(item)
    result = {key: value for key, value in selection.items() if key != "snapshots"}
    result["snapshots"] = [item for item in written if "series" in item]
    if any("series" not in item for item in written):
        result["pages"] = [item for item in written if "series" not in item]
    write_selection(root, result)
    return result


def _snapshot(root: Path, item: Mapping[str, Any], weeks: set[str] | None,
              countries: set[str] | None, headers: dict[str, str]) -> None:
    filename = str(item["filename"])
    if (root / filename).exists():
        return
    body = _get(str(item["url"]), headers)
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    text = body.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    kept = []
    for row in reader:
        week = (row.get("week") or "").strip()
        if weeks is not None and week not in weeks:
            continue
        iso = (row.get("country_iso2") or "").strip()
        if countries is not None and iso and iso not in countries:
            continue
        kept.append(row)
    fieldnames = list(reader.fieldnames or [])
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames, delimiter="\t", lineterminator="\n",
                            extrasaction="ignore")
    writer.writeheader()
    writer.writerows(kept)
    record_capture(root, filename, _marked(item, weeks, countries), output.getvalue().encode(),
                   captured_at=datetime.now(UTC), content_type="text/tab-separated-values")
    time.sleep(_PAUSE)


def _page(root: Path, item: Mapping[str, Any], headers: dict[str, str]) -> None:
    filename = str(item["filename"])
    if (root / filename).exists():
        return
    record_capture(root, filename, str(item["url"]), _get(str(item["url"]), headers),
                   captured_at=datetime.now(UTC), content_type="text/html")
    time.sleep(_PAUSE)


def _marked(item: Mapping[str, Any], weeks: set[str] | None, countries: set[str] | None) -> str:
    url = str(item["url"])
    marks = []
    if weeks is not None:
        marks.append("weeks=" + ",".join(sorted(weeks)))
    if countries is not None and item.get("series") == "countries":
        marks.append("countries=" + ",".join(sorted(countries)))
    if not marks:
        return url
    return url + "#" + "&".join(marks)


def _get(url: str, headers: dict[str, str]) -> bytes:
    request_headers = {"User-Agent": "WorldReset-research/0.1 (source archive capture)"}
    request_headers.update(headers)
    last: Exception | None = None
    for attempt in range(_ATTEMPTS):
        try:
            with httpx.Client(timeout=120.0, follow_redirects=True, headers=request_headers) as client:
                response = client.get(url)
                response.raise_for_status()
                if len(response.content) > MAX_BYTES:
                    raise ValueError(f"capture exceeds {MAX_BYTES} bytes: {url}")
                return response.content
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in {429, 500, 502, 503, 504}:
                raise
            last = exc
            time.sleep(min(60.0, _PAUSE * 2**attempt))
    assert last is not None
    raise last
