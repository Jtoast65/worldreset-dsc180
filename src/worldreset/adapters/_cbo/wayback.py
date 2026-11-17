"""Capture Wayback copies of CBO files exactly as served, with their response headers.

``capture_url`` decodes gzip and drops the headers, so a copy is fetched here with
``Accept-Encoding: identity``, its body read from ``iter_raw()`` and saved with
``record_capture`` as ``wayback/<timestamp>/<name>``; the headers (``x-archive-orig-last-modified``
and the rest) go next to it as ``<name>.headers.json``, a capture of its own. A body is gunzipped
only when parsed (``body``). A copy can stop at exactly 1 MiB or 5 MiB and still match its CDX
digest, so a copy counts only when ``complete`` parses it to the end.

web.archive.org refuses connections from cloud hosts: run ``acquire.py`` where it answers (a
laptop). Requests pause and retry as ``_eia/wayback`` does (about 15 a minute at most).
"""

from __future__ import annotations

import gzip
import io
import json
import re
import zipfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import httpx

from worldreset.adapters._eia.wayback import _politely, copy_url, list_copies
from worldreset.adapters.capture import record_capture

__all__ = ["body", "capture_copy", "complete", "copy_url", "headers_file", "list_copies", "orig_last_modified"]

MAX_BYTES = 64 * 1024 * 1024
_HREF = re.compile(r"""href\s*=\s*["']?([^"'\s>]*?(51135|51118)[^"'\s>]*?\.xlsx[^"'\s>]*)""", re.IGNORECASE)


def headers_file(filename: str) -> str:
    return f"{filename}.headers.json"


def body(data: bytes) -> bytes:
    """The bytes as the provider served them: gunzipped when the Archive kept a gzip body."""
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def complete(data: bytes, kind: str) -> bool:
    """True when the copy parses to its end: an xlsx is a whole zip whose members all read
    (a cut copy loses its central directory or fails a CRC); an HTML page reaches ``</html>``."""
    try:
        data = body(data)
    except (OSError, EOFError):
        return False
    if kind == "xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                return archive.testzip() is None and "[Content_Types].xml" in archive.namelist()
        except (zipfile.BadZipFile, OSError, EOFError):
            return False
    return b"</html>" in data[-4096:].lower()


def capture_copy(raw_root: Path, url: str, timestamp: str, name: str, kind: str, *,
                 headers: Mapping[str, str] | None = None) -> str | None:
    """Save the copy of ``url`` at ``timestamp`` as ``wayback/<timestamp>/<name>`` with its
    headers; reused when saved. None when the Archive no longer serves it or it is incomplete
    (nothing is saved then)."""
    filename = f"wayback/{timestamp}/{name}"
    if (Path(raw_root) / filename).exists():
        return filename if complete((Path(raw_root) / filename).read_bytes(), kind) else None
    request = {"Accept-Encoding": "identity", "User-Agent": "WorldReset-research/0.1 (archive capture)"}
    request.update(headers or {})
    wanted = copy_url(timestamp, url)

    def fetch() -> tuple[bytes, dict[str, str], str, str | None]:
        chunks, size = [], 0
        with (httpx.Client(timeout=120.0, follow_redirects=True, headers=request) as client,
              client.stream("GET", wanted) as response):
            response.raise_for_status()
            for chunk in response.iter_raw():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError(f"copy exceeds {MAX_BYTES} bytes: {wanted}")
                chunks.append(chunk)
            return (b"".join(chunks), dict(response.headers), str(response.url),
                    response.headers.get("content-type"))

    try:
        data, served, final_url, content_type = _politely(fetch)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 429 or error.response.status_code >= 500:
            raise
        return None
    except httpx.RemoteProtocolError:
        return None
    if not complete(data, kind):
        return None
    now = datetime.now(UTC)
    record_capture(raw_root, filename, wanted, data, captured_at=now, content_type=content_type,
                   final_url=final_url)
    record_capture(raw_root, headers_file(filename), wanted,
                   json.dumps(served, indent=1, sort_keys=True).encode() + b"\n",
                   captured_at=now, content_type="application/json", final_url=final_url)
    return filename


def orig_last_modified(headers: Mapping[str, str]) -> str | None:
    """The provider's own Last-Modified as the Archive kept it."""
    lowered = {key.lower(): value for key, value in headers.items()}
    return lowered.get("x-archive-orig-last-modified")


def page_text(data: bytes) -> str:
    """A saved page as text: gunzipped when the Archive kept a gzip body."""
    return body(data).decode("utf-8", errors="replace")


def find_file(family: str, vintage: str, *, at: str | None = None, start: str = "20170101",
              end: str = "20261231") -> str | None:
    """The cbo.gov URL of ``<family>-<vintage>...xlsx`` per the CDX index, for when the data page
    copy does not link it: the URL captured at ``at`` (a 14-digit timestamp) when given, else the
    URL with the earliest successful capture."""
    params = {"url": "cbo.gov", "matchType": "domain", "output": "json", "from": start, "to": end,
              "filter": ["statuscode:200", rf"original:.*{family}-{vintage}.*\.xlsx.*"],
              "fl": "timestamp,original", "limit": "2000"}

    def fetch() -> httpx.Response:
        response = httpx.get("https://web.archive.org/cdx/search/cdx", params=params, timeout=180.0)
        response.raise_for_status()
        return response

    rows = sorted(json.loads(_politely(fetch).text or "[]")[1:])
    if at is not None:
        rows = [row for row in rows if row[0] == at]
    return rows[0][1].replace("http://", "https://", 1) if rows else None


def data_page_files(html: str) -> list[str]:
    """Every 51135/51118 workbook URL a copy of CBO's budget-economic-data page links, absolute
    and in page order (file names before 2022-05 are irregular, so they are read, never built)."""
    urls: list[str] = []
    for match in _HREF.finditer(html):
        href = match[1].replace("&amp;", "&")
        href = re.sub(r"^(?:https?:)?(?://web\.archive\.org)?/web/\d{14}(?:[a-z_]+)?/", "", href)
        if href.startswith("/"):
            href = "https://www.cbo.gov" + href
        urls.append(href)
    return list(dict.fromkeys(urls))
