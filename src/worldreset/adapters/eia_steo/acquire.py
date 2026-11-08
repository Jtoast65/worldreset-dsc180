"""Capture Short-Term Energy Outlook issues and the evidence of their release times; write selection.json."""

from __future__ import annotations

import calendar
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters._eia import ZONE
from worldreset.adapters._eia.wayback import capture_copies, capture_copy, list_copies
from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.eia_steo.adapter import (
    RELEASE_TIME,
    archive_issues,
    base_file,
    notice_file,
    page_release,
    release_day,
    saved_at,
)
from worldreset.core.time_rules import at_local

OUTLOOK_URL = "https://www.eia.gov/outlooks/steo/outlook.php"
ARCHIVES_URL = "https://www.eia.gov/outlooks/steo/archives/{name}"
PAGE_URL = "https://www.eia.gov/outlooks/steo/"     # EIA's STEO home page: "Release Date: ..."
OUTLOOK_FILE = "steo-outlook.html"
PAGE_FILE = "steo.html"
PAGE_TRIES = 4

# The sample in samples/eia-steo/: the January 2025 issue (1.1 MB; released 2025-01-14; its
# correction notice of 2025-01-15 did not replace the workbook, saved 2025-01-08), its notice, the
# STEO page (175 KB) whose archive table lists it, and the Wayback copy of EIA's STEO home page
# that states its release day. Only table 2 (energy prices) is read.
SAMPLE: dict[str, Any] = {"issues": ["jan25"], "tables": ["2tab"]}


def _month_after(month: str) -> str:
    year, number = int(month[:4]), int(month[5:])
    return f"{year + 1}-01" if number == 12 else f"{year}-{number + 1:02d}"


def dating_copies(raw_root: Path, months: list[str]) -> tuple[list[str], dict[str, date]]:
    """For each issue month, a Wayback copy of EIA's STEO home page that states that issue's
    release day; returns every copy fetched and the day stated for each month dated.

    One CDX listing (one copy a day) covers every month. The page shows the latest issue, so a
    month's copies are tried from its last day backwards (the issue is out by then), then the next
    month's forwards (until the next issue replaces it), until one states a day in the month; at
    most ``PAGE_TRIES`` fetches a month. Every copy fetched is kept: it may date another issue.
    """
    last = _month_after(max(months))
    end = f"{last.replace('-', '')}{calendar.monthrange(int(last[:4]), int(last[5:]))[1]:02d}"
    stamps = list_copies(PAGE_URL, start=f"{min(months).replace('-', '')}01", end=end,
                         collapse="timestamp:8")
    saved: list[str] = []
    stated: dict[str, date] = {}
    for month in months:
        key, after = month.replace("-", ""), _month_after(month).replace("-", "")
        candidates = ([stamp for stamp in reversed(stamps) if stamp.startswith(key)]
                      + [stamp for stamp in stamps if stamp.startswith(after)])
        for stamp in candidates[:PAGE_TRIES]:
            filename = capture_copy(raw_root, PAGE_URL, stamp, PAGE_FILE)
            if filename is None:
                continue
            saved.append(filename)
            day = page_release((raw_root / filename).read_text(encoding="utf-8", errors="replace"))
            if day is not None and f"{day:%Y-%m}" == month:
                stated[month] = day
                break
    return list(dict.fromkeys(saved)), stated


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the evidence each issue's Records need, then write selection.json:

    - the STEO page (``outlook.php``), whose archive table lists every issue and its notice;
    - each issue's ``<code>_base.xlsx`` and, where the table links one, its correction notice
      (``notice_data_MM_DD_YYYY.php``);
    - the Wayback copies of EIA's STEO home page that state the release days (``dating_copies``,
      ``wayback/<timestamp>/steo.html``, listed as ``pages``);
    - for a reposted issue (a notice, and today's workbook saved after the release), the Wayback
      copies of its workbook from the release day to the notice day (``wayback/<timestamp>/
      <code>_base.xlsx``, listed as ``copies``): the Adapter reads one saved before the release
      as the first print.

    ``issues`` names file codes (``jan25``); or ``start_month`` and ``end_month`` (``YYYY-MM``)
    select every issue the archive table lists in that range. ``contact_email`` is unused.
    """
    del contact_email
    chosen = dict(selection)
    outlook = capture_url(raw_root, OUTLOOK_FILE, OUTLOOK_URL)
    listed = archive_issues(outlook.path.read_text(encoding="utf-8", errors="replace"))
    if "issues" not in chosen:
        start, end = chosen.pop("start_month"), chosen.pop("end_month")
        chosen["issues"] = [issue.code for issue in sorted(listed.values(), key=lambda i: i.month)
                            if start <= issue.month <= end]
    issues = [listed[code] for code in chosen["issues"] if code in listed]     # others: the Adapter's Gap
    for issue in issues:
        capture_url(raw_root, base_file(issue.code), ARCHIVES_URL.format(name=base_file(issue.code)))
        if issue.notice is not None:
            capture_url(raw_root, notice_file(issue.notice), ARCHIVES_URL.format(name=notice_file(issue.notice)))
    pages, stated = dating_copies(raw_root, [issue.month for issue in issues]) if issues else ([], {})
    copies: list[str] = []
    for issue in issues:
        if issue.notice is None:
            continue
        day = release_day(issue, stated.get(issue.month))
        book = openpyxl.load_workbook(raw_root / base_file(issue.code), read_only=True)
        try:
            reposted = saved_at(book) > at_local(day, RELEASE_TIME, ZONE)
        finally:
            book.close()
        if reposted:
            copies += capture_copies(raw_root, ARCHIVES_URL.format(name=base_file(issue.code)),
                                     base_file(issue.code), start=f"{day:%Y%m%d}", end=f"{issue.notice:%Y%m%d}")
    chosen |= {"outlook": OUTLOOK_FILE, "pages": pages, "copies": copies}
    write_selection(raw_root, chosen)
    return chosen
