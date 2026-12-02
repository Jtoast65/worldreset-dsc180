"""Capture the Advance Monthly Retail reports of a selection and write its selection.json.

The listings are ``historic_releases.html``, which links each report's PDF (``advYYMM.pdf``) and
spreadsheet twin, and the files' folder index, which also lists the ``.xls`` twins of 2022-01 to
2022-05 (the twin is ``rsYYMM.xls`` up to 2022-05, ``rsYYMM.xlsx`` from 2022-06); the release
days are ``MARTSreleasedates.xlsx``. Both are saved under the day they were read. Unless
``release_day_copies`` is false (for a machine the Archive refuses), each report's release day is
searched for a Wayback copy of ``marts_current.pdf`` taken at or after 8:30 a.m. that names the
report, and when that copy prints other numbers than the archive PDF, the archive PDF's own
Wayback listing is saved too (its first capture opens the archive's numbers).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from worldreset.adapters.capture import capture_url, load_capture, write_selection
from worldreset.adapters.census_eits.adapter import ZONE, months, scheduled_days
from worldreset.adapters.census_eits.report import read_pdf, release_days, same_numbers
from worldreset.adapters.wayback import capture_copy, capture_listing, read_copy, read_listing

LISTING_URL = "https://www.census.gov/retail/marts/historic_releases.html"
FOLDER = "https://www2.census.gov/retail/releases/historical/marts/"
RELEASE_DATES_URL = "https://www.census.gov/retail/marts/www/MARTSreleasedates.xlsx"
CURRENT_URL = "https://www.census.gov/retail/marts/www/marts_current.pdf"

# The sample in samples/census-eits/ (Xinyue, 2026-11-28): the reports of March 2020 (released
# 2020-04-15) and April 2020 (2020-05-15, the COVID drop), with their twins.
SAMPLE: dict[str, Any] = {"first_report": "2020-03", "last_report": "2020-04"}
# The backfill: every report released 2017-01-13 (December 2016) to 2026-08-14 (July 2026).
BACKFILL: dict[str, Any] = {"first_report": "2016-12", "last_report": "2026-07"}


def links(markup: str, base: str = FOLDER) -> dict[str, dict[str, str]]:
    """{report: {"pdf": url, "twin": url}} from a page's links to report files (absolute, or
    relative to ``base`` as in the folder's index)."""
    out: dict[str, dict[str, str]] = {}
    for href in re.findall(r'href="((?:https?://www2\.census\.gov/retail/releases/historical/marts/)?'
                           r'(?:adv|rs)\d{4}\.(?:pdf|xlsx?))"', markup):
        url = href if href.startswith("http") else base + href
        stem = Path(url).stem
        report = f"20{stem[-4:-2]}-{stem[-2:]}"
        kind = "pdf" if url.endswith(".pdf") else "twin_" + Path(url).suffix[1:]
        out.setdefault(report, {})[kind] = url
    return out


def twins(*pages: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """The listings' links merged, each report given its twin: the .xls up to 2022-05 (rs2201 to
    rs2205 were also posted as .xlsx on 2022-07-15; the listing links only those, the folder's
    index both), the .xlsx from 2022-06."""
    out: dict[str, dict[str, str]] = {}
    for page in pages:
        for report, found in page.items():
            out.setdefault(report, {}).update(found)
    for report, found in out.items():
        twin = found.get("twin_xls") if report <= "2022-05" else found.get("twin_xlsx")
        if twin:
            found["twin"] = twin
    return out


def _copy(raw_root: Path, report: str, opens: datetime) -> str | None:
    """The first Wayback copy of ``marts_current.pdf`` taken on the release day at or after
    ``opens`` that names ``report``, or None."""
    day = opens.astimezone(ZoneInfo(ZONE)).date()
    listed = capture_listing(raw_root, CURRENT_URL, f"wayback-listings/marts_current-{day:%Y%m%d}.json",
                             start=f"{day:%Y%m%d}", end=f"{day + timedelta(1):%Y%m%d}")
    for row in read_listing(Path(raw_root) / listed):
        if row.statuscode != "200" or row.time < opens or \
                row.time.astimezone(ZoneInfo(ZONE)).date() != day:
            continue
        copy = capture_copy(raw_root, CURRENT_URL, row.timestamp, f"marts_current-{day:%Y%m%d}.pdf",
                            digest=row.digest, complete=lambda body: body.rstrip().endswith(b"%%EOF"))
        if copy is None:
            continue
        try:
            if read_pdf(read_copy(lambda name: load_capture(raw_root, name), copy.locator)).report == report:
                return copy.locator
        except ValueError:
            continue
    return None


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Read the listing and the release days, capture each report's PDF and twin and any
    release-day copy, then write selection.json. The Census Bureau asks for no contact header;
    ``contact_email`` is unused."""
    del contact_email
    raw_root = Path(raw_root)
    today = datetime.now(UTC).strftime("%Y%m%d")
    listing = capture_url(raw_root, f"listing/historic_releases-{today}.html", LISTING_URL, timeout=120.0)
    index = capture_url(raw_root, f"listing/marts-folder-{today}.html", FOLDER, timeout=120.0)
    dates = capture_url(raw_root, f"listing/MARTSreleasedates-{today}.xlsx", RELEASE_DATES_URL,
                        timeout=120.0)
    wanted = months(selection["first_report"], selection["last_report"])
    days = scheduled_days(release_days(dates.path), wanted)
    found = twins(links(listing.path.read_text(encoding="utf-8", errors="replace")),
                  links(index.path.read_text(encoding="utf-8", errors="replace")))
    reports: dict[str, dict[str, Any]] = {}
    for report in wanted:
        urls = found.get(report, {})
        if "pdf" not in urls or "twin" not in urls:
            continue
        files: dict[str, Any] = {"pdf": f"reports/{Path(urls['pdf']).name}",
                                 "twin": f"reports/{Path(urls['twin']).name}",
                                 "copy": None, "archive_listing": None}
        pdf = capture_url(raw_root, files["pdf"], urls["pdf"], timeout=120.0)
        capture_url(raw_root, files["twin"], urls["twin"], timeout=120.0)
        if selection.get("release_day_copies", True):
            opens = datetime.combine(days[report], read_pdf(pdf.path.read_bytes()).release_time,
                                     ZoneInfo(ZONE))
            copy = _copy(raw_root, report, opens)
            files["copy"] = copy
            if copy is not None:
                body = read_copy(lambda name: load_capture(raw_root, name), copy)
                if not same_numbers(read_pdf(body), read_pdf(pdf.path.read_bytes())):
                    files["archive_listing"] = capture_listing(
                        raw_root, urls["pdf"], f"wayback-listings/{Path(urls['pdf']).name}.json",
                        start=f"{days[report]:%Y%m%d}", end=f"{datetime.now(UTC):%Y%m%d}")
        reports[report] = files
    result = {"first_report": selection["first_report"], "last_report": selection["last_report"],
              **({"release_day_copies": False} if selection.get("release_day_copies") is False else {}),
              "listing": listing.locator, "folder": index.locator, "release_dates": dates.locator, "reports": reports}
    write_selection(raw_root, result)
    return result
