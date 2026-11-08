"""Capture Electric Power Monthly table ZIPs, the copies of the EPM page that date them and EIA's
revision-notice page; write selection.json."""

from __future__ import annotations

import calendar
import io
import re
import zipfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from worldreset.adapters._eia.wayback import capture_copy, list_copies
from worldreset.adapters.capture import capture_url, load_capture, record_capture, write_selection
from worldreset.adapters.eia_electricity_epm.adapter import (
    MONTHS,
    PAGE_URL,
    REVISED,
    SCOPE,
    last_modified_file,
    page_release,
    parse_issue,
    shift,
    zip_file,
)

ARCHIVE_URL = "https://www.eia.gov/electricity/monthly/archive/{name}.zip"
CURRENT_URL = "https://www.eia.gov/electricity/monthly/current_month/{name}.zip"
NOTICE_URL = "https://www.eia.gov/electricity/monthly/includes/revision-notice.php"
_CURRENT = re.compile(r"current_month/([a-z]+\d{4})\.zip")

# The sample in samples/eia-electricity-epm/: the issues released in September 2026 (data for
# July 2026) and October 2026 (data for August 2026), cut to tables 5.3, 5.6.A, 6.1 and 6.6, and
# the Wayback copies of the EPM page that date them, so July 2026 shows a first print and its
# revision, and 6.6 a planned retirement that moves and one that leaves.
SAMPLE: dict[str, Any] = {"issues": ["september2026", "october2026"],
                          "tables": ["Table_5_03.xlsx", "Table_5_06_A.xlsx", "Table_6_01.xlsx", "Table_6_06.xlsx"]}


def issue_names(start_month: str, end_month: str) -> list[str]:
    """Archive names of the issues released from ``start_month`` to ``end_month`` (``YYYY-MM``)."""
    names = []
    month = start_month
    while month <= end_month:
        names.append(f"{MONTHS[int(month[5:]) - 1]}{month[:4]}")
        month = shift(month, 1)
    return names


def _filtered_zip(body: bytes, members: list[str]) -> bytes:
    """The ZIP with only the named members, each copied byte for byte with its own date."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(body)) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            if Path(info.filename).name in members:
                target.writestr(info, source.read(info))
    return out.getvalue()


def _capture_zip(raw_root: Path, name: str, url: str, tables: list[str] | None) -> None:
    _capture_last_modified(raw_root, name, url)
    filename = zip_file(name)
    if not tables:
        capture_url(raw_root, filename, url, max_bytes=64 * 1024 * 1024, timeout=120.0)
        return
    if (raw_root / filename).exists():
        load_capture(raw_root, filename)
        return
    with httpx.Client(timeout=120.0, follow_redirects=True,
                      headers={"User-Agent": "WorldReset-research/0.1 (source archive capture)"}) as client:
        response = client.get(url)
        response.raise_for_status()
    record_capture(raw_root, filename, url, _filtered_zip(response.content, tables),
                   captured_at=datetime.now(UTC), content_type=response.headers.get("content-type"),
                   final_url=f"{url}#filtered=members={','.join(tables)}")


def _capture_last_modified(raw_root: Path, name: str, url: str) -> None:
    """Save the ZIP's ``Last-Modified`` header, when the archive copy went up: the evidence that
    a table EIA rewrote after release was public (a member's date is only when it was written).
    A later rerun that sees another value refuses to overwrite it (``record_capture``)."""
    response = httpx.head(url, follow_redirects=True, timeout=60.0,
                          headers={"User-Agent": "WorldReset-research/0.1 (source archive capture)"})
    response.raise_for_status()
    record_capture(raw_root, last_modified_file(name), url, response.headers["last-modified"].encode("ascii"),
                   captured_at=datetime.now(UTC), content_type="text/plain")


def dating_copies(raw_root: Path, months: list[str], *, tries: int = 10) -> list[str]:
    """For each issue month, the Wayback copy of the EPM page that dates that issue.

    A copy dates the issue whose data month it names ("Data for August 2026": the issue two
    months later). One CDX listing (one copy a day) covers every month. An issue is usually out
    by its month's last copy, so that copy is tried first; when it still shows an earlier issue
    (EIA released late: november2017 on 2017-12-01, june2022 on 2022-07-06), the copies after it
    are tried in order until one names the issue's data month or a later one, at most ``tries``
    fetches an issue. Every copy fetched is kept (it may date another issue).
    """
    last = shift(max(months), 1)
    stamps = list_copies(PAGE_URL, start=min(months).replace("-", "") + "01",
                         end=f"{last.replace('-', '')}{calendar.monthrange(int(last[:4]), int(last[5:]))[1]:02d}",
                         collapse="timestamp:8")
    saved: list[str] = []
    for month in months:
        key, data_month = month.replace("-", ""), shift(month, -2)
        candidates = [stamp for stamp in stamps if stamp.startswith(key)][-1:] + [
            stamp for stamp in stamps if stamp[:6] > key]
        for stamp in candidates[:tries]:
            filename = capture_copy(raw_root, PAGE_URL, stamp, "monthly.html")
            if filename is None:
                continue
            saved.append(filename)
            stated = page_release((raw_root / filename).read_bytes().decode("utf-8", errors="replace"))
            if stated and stated[0] >= data_month:
                break
    return list(dict.fromkeys(saved))


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture today's EPM page, each issue's table ZIP and the Wayback copies of the EPM page
    that date the issues, then write selection.json.

    ``issues`` names archive names (``january2025``); or ``start_month`` and ``end_month`` select
    the issues released in that range. The current issue's ZIP comes from ``current_month/``, the
    others from ``archive/``. With ``tables`` (file names, all in the scope) each ZIP is saved as a
    filtered copy holding only those members. Each dating copy is saved as
    ``wayback/<timestamp>/monthly.html`` (``dating_copies``). When an issue EIA revised after
    release is selected (``REVISED``), EIA's revision-notice page is saved as
    ``page/revision-notice-<YYYYMMDD>.html`` (``notice``). ``contact_email`` is unused.
    """
    del contact_email
    chosen = dict(selection)
    if "issues" not in chosen:
        chosen["issues"] = issue_names(chosen.pop("start_month"), chosen.pop("end_month"))
    tables = chosen.pop("tables", None)
    if tables and not all(SCOPE.fullmatch(table) for table in tables):
        raise ValueError("tables names a file outside the scope")
    today = datetime.now(UTC).strftime("%Y%m%d")
    pages = [f"page/live-{today}/monthly.html"]
    live = capture_url(raw_root, pages[0], PAGE_URL)
    current = _CURRENT.search(live.path.read_text(encoding="utf-8", errors="replace"))
    for name in chosen["issues"]:
        url = (CURRENT_URL if current and current.group(1) == name else ARCHIVE_URL).format(name=name)
        _capture_zip(raw_root, name, url, tables)
    pages += dating_copies(raw_root, [parse_issue(name).month for name in chosen["issues"]])
    chosen["pages"] = list(dict.fromkeys(pages))
    if any(name in REVISED for name in chosen["issues"]):
        chosen["notice"] = f"page/revision-notice-{today}.html"
        capture_url(raw_root, chosen["notice"], NOTICE_URL)
    write_selection(raw_root, chosen)
    return chosen
