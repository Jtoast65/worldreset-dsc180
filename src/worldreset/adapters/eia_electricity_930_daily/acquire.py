"""Capture EIA-930 Grid Monitor workbooks and six-month files for a selection; write selection.json.

Every workbook is today's snapshot of a respondent's whole history (US48 37 MB, a large balancing
authority near 100 MB), and each six-month file holds every balancing authority (25-50 MB). The
backfill keeps them whole. With ``"filter": true`` (the sample) each is saved as a filtered copy
holding only what the selection reads: a workbook keeps its two Published sheets and the window's
local dates, a six-month file its header and the window's rows of the selected authorities. The
cut is named in the capture's URL fragment, as the Reddit samples do.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import openpyxl

from worldreset.adapters._eia.grid930 import (
    DAILY_SHEET,
    HOURLY_SHEET,
    SIX_MONTH_FAMILIES,
    six_month_file,
    six_month_header,
)
from worldreset.adapters.capture import capture_url, load_capture, record_capture, write_selection
from worldreset.adapters.eia_electricity_930_daily.adapter import selected_days, workbook_file

WORKBOOK_URL = "https://www.eia.gov/electricity/gridmonitor/knownissues/xls/{name}.xlsx"
SIX_MONTH_URL = "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/{name}"
MAX_BYTES = 256 * 1024 * 1024

# The sample in samples/eia-electricity-930-daily/: US48 and Avista (AVA, Pacific time) over the
# spring 2025 clock change (a 23-hour day on 2025-03-09), as filtered copies, with the three
# six-month families of that half-year cut to AVA's rows.
SAMPLE: dict[str, Any] = {"respondents": ["Region_US48", "AVA"], "start_day": "2025-03-07",
                          "end_day": "2025-03-11", "filter": True}


def six_month_names(start: date, end: date) -> list[str]:
    """Every family's file for each half-year the days touch."""
    halves = sorted({(day.year, day.month <= 6) for day in (start + timedelta(n)
                     for n in range((end - start).days + 1))}, key=lambda half: (half[0], not half[1]))
    return [six_month_file(family, year, first) for year, first in halves for family in SIX_MONTH_FAMILIES]


def _download(url: str) -> tuple[bytes, str | None, datetime]:
    chunks: list[bytes] = []
    size = 0
    headers = {"User-Agent": "WorldReset-research/0.1 (source archive capture)"}
    with (httpx.Client(timeout=120.0, follow_redirects=True, headers=headers) as client,
          client.stream("GET", url) as response):
        response.raise_for_status()
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError(f"capture exceeds {MAX_BYTES} bytes: {url}")
            chunks.append(chunk)
        return b"".join(chunks), response.headers.get("content-type"), datetime.now(UTC)


def _as_day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def filtered_workbook(body: bytes, start: date, end: date) -> bytes:
    """The two Published sheets of a workbook, with only the rows of local dates start..end."""
    source = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    target = openpyxl.Workbook(write_only=True)
    try:
        for sheet in (HOURLY_SHEET, DAILY_SHEET):
            rows = source[sheet].iter_rows(values_only=True)
            header = next(rows)
            column = list(header).index("Local date")
            out = target.create_sheet(sheet)
            out.append(list(header))
            for row in rows:
                day = _as_day(row[column]) if len(row) > column else None
                if day is not None and start <= day <= end:
                    out.append(list(row))
    finally:
        source.close()
    stream = io.BytesIO()
    target.save(stream)
    return stream.getvalue()


def filtered_six_month(body: bytes, family: str, authorities: set[str], start: date, end: date) -> bytes:
    text = body.decode("utf-8-sig")
    lines = text.splitlines()
    six_month_header(family, lines[0])
    kept = [lines[0]]
    for line in lines[1:]:
        row = next(csv.reader(io.StringIO(line)), [])
        if len(row) < 2 or row[0] not in authorities:
            continue
        month, day, year = (int(part) for part in row[1].split("/"))
        if start <= date(year, month, day) <= end:
            kept.append(line)
    return ("\n".join(kept) + "\n").encode()


def _capture_filtered(raw_root: Path, filename: str, url: str, cut: str, reduce: Any) -> None:
    if (raw_root / filename).exists():
        load_capture(raw_root, filename)
        return
    body, content_type, captured_at = _download(url)
    record_capture(raw_root, filename, url, reduce(body), captured_at=captured_at,
                   content_type=content_type, final_url=f"{url}#filtered={cut}")


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture each respondent's workbook (``Region_US48``, ``Region_CAL``, ``CISO``) and the six-month
    files of every family for the half-years the days touch (or the ``six_month`` names given),
    then write selection.json. ``contact_email`` is unused."""
    del contact_email
    chosen = dict(selection)
    start, end = selected_days(chosen)
    filtering = bool(chosen.pop("filter", False))
    names = chosen.pop("six_month_names", None) or six_month_names(start, end)
    authorities = {name for name in chosen["respondents"] if not name.startswith("Region_")}
    span = f"{start.isoformat()}..{end.isoformat()}"
    for name in chosen["respondents"]:
        url = WORKBOOK_URL.format(name=name)
        if filtering:
            _capture_filtered(raw_root, workbook_file(name), url,
                              f"sheets=Published Hourly Data,Published Daily Data;local_dates={span}",
                              lambda body: filtered_workbook(body, start, end))
        else:
            capture_url(raw_root, workbook_file(name), url, max_bytes=MAX_BYTES, timeout=120.0)
    chosen["six_month"] = []
    for name in names:
        filename, url = f"sixmonth/{name}", SIX_MONTH_URL.format(name=name)
        family = name.split("_")[1]
        if filtering:
            _capture_filtered(raw_root, filename, url,
                              f"authorities={','.join(sorted(authorities))};data_dates={span}",
                              lambda body, family=family: filtered_six_month(body, family, authorities,
                                                                             start, end))
        else:
            capture_url(raw_root, filename, url, max_bytes=MAX_BYTES, timeout=120.0)
        chosen["six_month"].append(filename)
    write_selection(raw_root, chosen)
    return chosen
