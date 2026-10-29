"""Capture Electric Power Monthly table ZIPs and the copies of the EPM page; write selection.json."""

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
    SCOPE,
    page_release,
    parse_issue,
    zip_file,
)

ARCHIVE_URL = "https://www.eia.gov/electricity/monthly/archive/{name}.zip"
CURRENT_URL = "https://www.eia.gov/electricity/monthly/current_month/{name}.zip"
_CURRENT = re.compile(r"current_month/([a-z]+\d{4})\.zip")

# The sample in samples/eia-electricity-epm/: the issues released in September 2026 (data for
# July 2026) and October 2026 (data for August 2026, released 2026-10-23 per today's page), cut to
# tables 5.3, 5.6.A and 6.4, so July 2026 shows a first print and its revision. Only the current
# issue is dated by today's page; the sample opens the September issue at the end of September
# with the development fallback, which the backfill never sets.
SAMPLE: dict[str, Any] = {"issues": ["september2026", "october2026"],
                          "tables": ["Table_5_03.xlsx", "Table_5_06_A.xlsx", "Table_6_04.xlsx"],
                          "release_day_fallback": "end_of_issue_month"}


def issue_names(start_month: str, end_month: str) -> list[str]:
    """Archive names of the issues released from ``start_month`` to ``end_month`` (``YYYY-MM``)."""
    names = []
    year, month = (int(part) for part in start_month.split("-"))
    while f"{year}-{month:02d}" <= end_month:
        names.append(f"{MONTHS[month - 1]}{year}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return names


def _filtered_zip(body: bytes, members: list[str]) -> bytes:
    """The ZIP with only the named members, each copied byte for byte."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(body)) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            if Path(info.filename).name in members:
                target.writestr(info, source.read(info))
    return out.getvalue()


def _capture_zip(raw_root: Path, name: str, url: str, tables: list[str] | None) -> None:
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


def _month_after(month: str) -> str:
    year, number = (int(part) for part in month.split("-"))
    return f"{year + 1}-01" if number == 12 else f"{year}-{number + 1:02d}"


def dating_copies(raw_root: Path, months: list[str], *, tries: int = 6) -> list[str]:
    """For each issue month, the Wayback copy of the EPM page that dates that issue.

    One CDX listing (one copy a day) covers every month. A month's issue is usually out by its
    last copy, so the copies are tried from the month's last day backwards, then from the first
    day of the next month forwards, until one states a release day in the month; at most
    ``tries`` copies a month are fetched. Every copy fetched is kept (it may date another issue).
    """
    first, last = min(months), _month_after(max(months))
    end_year, end_month = (int(part) for part in last.split("-"))
    stamps = list_copies(PAGE_URL, start=first.replace("-", "") + "01",
                         end=f"{last.replace('-', '')}{calendar.monthrange(end_year, end_month)[1]:02d}",
                         collapse="timestamp:8")
    saved: list[str] = []
    for month in months:
        key, after = month.replace("-", ""), _month_after(month).replace("-", "")
        candidates = ([stamp for stamp in reversed(stamps) if stamp.startswith(key)]
                      + [stamp for stamp in stamps if stamp.startswith(after)])
        for stamp in candidates[:tries]:
            filename = capture_copy(raw_root, PAGE_URL, stamp, "monthly.html")
            if filename is None:
                continue
            saved.append(filename)
            stated = page_release((raw_root / filename).read_bytes().decode("utf-8", errors="replace"))
            if stated and f"{stated[1].year}-{stated[1].month:02d}" == month:
                break
    return list(dict.fromkeys(saved))


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture today's EPM page and each issue's table ZIP, then write selection.json.

    ``issues`` names archive names (``january2025``); or ``start_month`` and ``end_month`` select
    the issues released in that range. The current issue's ZIP comes from ``current_month/``, the
    others from ``archive/``. With ``tables`` (file names, all in the scope) each ZIP is saved as a
    filtered copy holding only those members. With ``"wayback": true`` the Wayback copy of the EPM
    page that dates each issue is captured as ``wayback/<timestamp>/monthly.html``
    (``dating_copies``). ``contact_email`` is unused.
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
    if chosen.pop("wayback", False):
        pages += dating_copies(raw_root, [parse_issue(name).month for name in chosen["issues"]])
    chosen["pages"] = list(dict.fromkeys(pages))
    write_selection(raw_root, chosen)
    return chosen
