"""Capture what an EIA-930 selection needs: the Grid Monitor workbooks, the six-month files, EIA's
reference tables and the pages the time rules rest on; write selection.json.

Every workbook is today's snapshot of a respondent's whole history (US48 37 MB, a large balancing
authority near 100 MB), and each six-month file holds every balancing authority (25-50 MB). The
backfill keeps them whole. With ``"filter": true`` (the sample) each is saved as a filtered copy
holding only what the selection reads: a workbook keeps its two Published sheets and the window's
local dates, a six-month file its header and the window's rows of the selected authorities. The
cut is named in the capture's URL fragment, as the Reddit samples do.

eia.gov answers a file it does not have with HTTP 200 and its HTML Grid Monitor page (a retired
authority's workbook, a mistyped name). Such an answer is not captured: the Adapter finds the file
missing and records a Gap.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import openpyxl

from worldreset.adapters._eia.grid930 import (
    DAILY_SHEET,
    HOURLY_SHEET,
    SIX_MONTH_FAMILIES,
    six_month_header,
)
from worldreset.adapters._eia.wayback import capture_copy
from worldreset.adapters.capture import capture_url, load_capture, record_capture, write_selection
from worldreset.adapters.eia_electricity_930_daily.adapter import (
    ABOUT_COPY,
    ABOUT_FILE,
    ABOUT_URL,
    GUIDE_COPY,
    GUIDE_FILE,
    GUIDE_URL,
    NEW_GUIDE_COPY,
    NEW_GUIDE_FILE,
    NEW_GUIDE_URL,
    REFERENCE_FILE,
    evidence_files,
    selected_days,
    workbook_file,
)

WORKBOOK_URL = "https://www.eia.gov/electricity/gridmonitor/knownissues/xls/{name}.xlsx"
SIX_MONTH_URL = "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/{name}"
# EIA's list of the six-month files it publishes (SUBREGION begins with 2018 Jul_Dec).
FILE_LIST = "sixmonth/EIA930_File_List_Meta.csv"
FILE_LIST_URL = SIX_MONTH_URL.format(name="EIA930_File_List_Meta.csv")
REFERENCE_URL = "https://www.eia.gov/electricity/930-content/EIA930_Reference_Tables.xlsx"
MAX_BYTES = 256 * 1024 * 1024
HEADERS = {"User-Agent": "WorldReset-research/0.1 (source archive capture)"}

# The sample in samples/eia-electricity-930-daily/: US48 and Avista (AVA, Pacific time) over the
# spring 2025 clock change (a 23-hour day on 2025-03-09), as filtered copies, with the three
# six-month families of that half-year cut to AVA's rows.
SAMPLE: dict[str, Any] = {"respondents": ["Region_US48", "AVA"], "start_day": "2025-03-07",
                          "end_day": "2025-03-11", "filter": True}


def six_month_names(file_list: str, start: date, end: date) -> list[str]:
    """The six-month files of every family that EIA's file list (``EIA930_File_List_Meta.csv``)
    names for the half-years the days touch, in the list's order."""
    names = []
    for row in csv.DictReader(io.StringIO(file_list)):
        year, first_half = int(row["YEAR"]), row["PERIOD"] == "1"
        half = (date(year, 1, 1), date(year, 6, 30)) if first_half else (date(year, 7, 1), date(year, 12, 31))
        if row["DESCRIPTION"] in SIX_MONTH_FAMILIES and half[0] <= end and start <= half[1]:
            names.append(row["FILENAME"])
    return names


def _download(url: str) -> tuple[bytes, str, str, datetime]:
    """The body, content type, final URL and receipt time of one GET."""
    chunks: list[bytes] = []
    size = 0
    with (httpx.Client(timeout=120.0, follow_redirects=True, headers=HEADERS) as client,
          client.stream("GET", url) as response):
        response.raise_for_status()
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError(f"capture exceeds {MAX_BYTES} bytes: {url}")
            chunks.append(chunk)
        return b"".join(chunks), response.headers["content-type"], str(response.url), datetime.now(UTC)


def _capture(raw_root: Path, filename: str, url: str, cut: str | None = None,
             reduce: Callable[[bytes], bytes] | None = None) -> None:
    """Capture one data file whole or, with ``cut``, as the filtered copy ``reduce`` makes. A
    capture already retained is reused only when it was made from the same URL with the same cut;
    a copy cut for another window is an error, never a silent reuse. Every file asked for is one
    EIA lists (its reference tables, its six-month file list), so eia.gov's HTML answer for a file
    it does not have (HTTP 200) is an error, never a capture or a quiet missing respondent."""
    filtered = None if cut is None else f"{url}#filtered={cut}"
    if (raw_root / filename).exists():
        prior = load_capture(raw_root, filename)
        if prior.requested_url != url or (filtered is not None and prior.url != filtered):
            raise FileExistsError(f"{filename} holds {prior.url}, not {filtered or url}")
        return
    body, content_type, final_url, captured_at = _download(url)
    if content_type.startswith("text/html"):
        raise ValueError(f"eia.gov answered {url} with an HTML page, not the file")
    record_capture(raw_root, filename, url, reduce(body) if reduce else body, captured_at=captured_at,
                   content_type=content_type, final_url=filtered or final_url)


def _as_day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def filtered_workbook(body: bytes, start: date, end: date) -> bytes:
    """The two Published sheets of a workbook: the daily rows of local dates start..end and the
    hourly rows of a day more on each side, so every hour a daily total sums is kept even where
    the hourly sheet dates hours on a fixed UTC-5 (MISO, LGEE)."""
    source = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    target = openpyxl.Workbook(write_only=True)
    try:
        for sheet, first, last in ((HOURLY_SHEET, start - timedelta(1), end + timedelta(1)),
                                   (DAILY_SHEET, start, end)):
            rows = source[sheet].iter_rows(values_only=True)
            header = next(rows)
            column = list(header).index("Local date")
            out = target.create_sheet(sheet)
            out.append(list(header))
            for row in rows:
                day = _as_day(row[column]) if len(row) > column else None
                if day is not None and first <= day <= last:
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


def _wayback(raw_root: Path, url: str, timestamp: str, name: str) -> None:
    if capture_copy(raw_root, url, timestamp, name, HEADERS) is None:
        raise RuntimeError(f"the Wayback Machine no longer serves {url} at {timestamp}")


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture EIA's reference tables, the evidence pages (``evidence_files``), each respondent's
    workbook (``Region_US48``, ``Region_CAL``, ``CISO``) and the six-month files EIA lists for the
    half-years the days touch, then write selection.json. ``contact_email`` is unused."""
    del contact_email
    chosen = dict(selection)
    start, end = selected_days(chosen)
    filtering = bool(chosen.pop("filter", False))
    _capture(raw_root, REFERENCE_FILE, REFERENCE_URL)
    evidence = evidence_files(chosen["respondents"], start)
    capture_url(raw_root, ABOUT_FILE, ABOUT_URL, headers=HEADERS)
    _wayback(raw_root, ABOUT_URL, ABOUT_COPY, "about.html")
    if GUIDE_FILE in evidence:
        _wayback(raw_root, GUIDE_URL, GUIDE_COPY, "UserGuideAndKnownIssues.pdf")
    if NEW_GUIDE_FILE in evidence:
        _wayback(raw_root, NEW_GUIDE_URL, NEW_GUIDE_COPY, "userguide-knownissues.pdf")
    span = f"{start.isoformat()}..{end.isoformat()}"
    hourly_span = f"{(start - timedelta(1)).isoformat()}..{(end + timedelta(1)).isoformat()}"
    for name in chosen["respondents"]:
        url = WORKBOOK_URL.format(name=name)
        if filtering:
            _capture(raw_root, workbook_file(name), url,
                     f"sheets=Published Hourly Data,Published Daily Data;local_dates={span};"
                     f"hourly_local_dates={hourly_span}",
                     lambda body: filtered_workbook(body, start, end))
        else:
            _capture(raw_root, workbook_file(name), url)
    _capture(raw_root, FILE_LIST, FILE_LIST_URL)
    file_list = load_capture(raw_root, FILE_LIST).path.read_text(encoding="utf-8-sig")
    authorities = {name for name in chosen["respondents"] if not name.startswith("Region_")}
    chosen["six_month"] = []
    for name in six_month_names(file_list, start, end):
        filename, url = f"sixmonth/{name}", SIX_MONTH_URL.format(name=name)
        family = name.split("_")[1]
        if filtering:
            _capture(raw_root, filename, url,
                     f"authorities={','.join(sorted(authorities))};data_dates={span}",
                     lambda body, family=family: filtered_six_month(body, family, authorities, start, end))
        else:
            _capture(raw_root, filename, url)
        chosen["six_month"].append(filename)
    write_selection(raw_root, chosen)
    return chosen
