"""Capture the euro-indicators feed, the HICP first-release answers, Eurostat's originals of
corrected months, each release's page and PDF, and the Wayback first versions (see README.md).

A selection:

    {"feed_pages": [1, ..., 9], "start_day": "2017-01-01", "end_day": "2026-08-31",
     "codes": null,                 # or a list: documents only for these releases
     "documents": true,             # capture each release's page, PDF and first version
     "hicp": ["2017-01", ..., "2026-08"],
     "originals": ORIGINALS,
     "filter": false}               # true (the sample): originals cut to the cells read

``acquire`` adds ``copies`` (release code -> the Wayback copy that is its first version) and
writes the selection. Every capture already retained is reused unfetched, so a stopped run is
rerun as it was.
"""

from __future__ import annotations

import io
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import openpyxl

from worldreset.adapters._eurostat.feed import (
    FEED_PAUSE_SECONDS,
    FEED_URL,
    FeedEntry,
    feed_file,
    parse_feed,
)
from worldreset.adapters.capture import capture_url, load_capture, record_capture, write_selection
from worldreset.adapters.eurostat_releases.adapter import (
    PAGE_FORMS,
    dataset,
    hicp_file,
    index_unit,
    listing_file,
    original_file,
    page_file,
    pdf_file,
    upload_time,
)
from worldreset.adapters.eurostat_releases.originals import workbook_key
from worldreset.adapters.eurostat_releases.release_page import (
    corrigendum_time,
    html_release,
    pdf_link,
    pdf_text,
)
from worldreset.adapters.wayback import (
    capture_copy,
    capture_listing,
    copy_time,
    first_of_each_content,
    read_copy,
    read_listing,
)

API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
CIRCABC = "https://circabc.europa.eu/rest/download/{node}"
PAGE_URL = "https://ec.europa.eu/eurostat/product?code={code}"
TEN = ["CP00", "TOT_X_NRG", "TOT_X_NRG_FOOD_NP", "TOT_X_NRG_FOOD", "FOOD", "FOOD_P", "FOOD_NP",
       "NRG", "IGD_NNRG", "SERV"]
# The site answers 429 above about 6 requests a minute, and a page is two requests
# (product?code= redirects): pages 15 s apart with a PDF between each, 20 s apart without,
# answered 429 after 140 and 18 captures. 20 s between all captures keeps under it.
PAGE_PAUSE_SECONDS = 20.0
API_PAUSE_SECONDS = 1.0
# Eurostat's originals of first-release months it later overwrote, linked from each dataset's
# description (the adapter refuses a month the description names without its original here).
ORIGINALS: list[dict[str, Any]] = [
    # "Difference in first published data ECOICOP V1 for 12-2025.xlsx": column A uploaded on
    # 6 February 2026 ("wrongly updated", today's prc_hicp_fp), column B the original of
    # 17 January 2026.
    {"month": "2025-12", "release": "FIN", "node": "36f02bee-bccd-4578-b4f4-7fc0ad2f4718",
     "format": "xlsx"},
    # Folder "First released data - vintage 25-02-2026": prc_hicp_fpd as loaded for the
    # 2026-02-25 final release.
    {"month": "2026-01", "release": "FIN", "node": "b577b288-a161-49ae-8b2b-88f0a750f807",
     "format": "eurobase"},
]

# The sample in samples/eurostat-releases/: feed page 1 (2023-07..2026-11); the documents of the
# 2025-12 flash and final, the 2026-01 flash (corrected the next day, with its Wayback first
# version) and the 2026-01 final; HICP 2025-12 and 2026-01 with Eurostat's originals of both
# finals, cut to the ten aggregates. No PDF-era release: every one of their PDFs names press-office
# staff in its contact box, and the sample holds no personal data.
SAMPLE: dict[str, Any] = {
    "feed_pages": [1], "start_day": "2026-01-01", "end_day": "2026-03-31",
    "codes": ["2-07012026-ap", "2-19012026-ap", "2-04022026-ap", "2-25022026-ap"],
    "documents": True, "hicp": ["2025-12", "2026-01"], "originals": ORIGINALS, "filter": True,
}


def hicp_url(month: str) -> str:
    fpd = month >= "2026-01"
    dim = "coicop18" if fpd else "coicop"
    codes = "".join(f"&{dim}={'TOTAL' if fpd and code == 'CP00' else code}" for code in TEN)
    return (f"{API}/{dataset(month)}?format=JSON&lang=EN&time={month}"
            f"&unit=RCH_A&unit=RCH_M&unit={index_unit(month)}{codes}")


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture what the selection names, then write it with the ``copies`` found. Eurostat and
    CIRCABC ask for no contact header; web.archive.org is reached through the shared module."""
    del contact_email
    root = Path(raw_root)
    chosen = dict(selection)
    entries: dict[str, FeedEntry] = {}
    for page in chosen["feed_pages"]:
        _fetch(root, feed_file(page), FEED_URL.format(page=page), FEED_PAUSE_SECONDS)
        for entry in parse_feed((root / feed_file(page)).read_bytes()):
            entries.setdefault(entry.code, entry)
    for month in chosen.get("hicp", []):
        _fetch(root, hicp_file(month), hicp_url(month), API_PAUSE_SECONDS)
    for item in chosen.get("originals", []):
        _original(root, item, filtered=bool(chosen.get("filter")))
    copies: dict[str, str] = {}
    if chosen.get("documents"):
        first, last = (datetime.fromisoformat(chosen[key]).date() for key in ("start_day", "end_day"))
        codes = chosen.get("codes")
        for entry in sorted(entries.values(), key=lambda entry: entry.published):
            if first <= entry.published.date() <= last and (codes is None or entry.code in codes):
                copy = _documents(root, entry)
                if copy is not None:
                    copies[entry.code] = copy
    chosen["copies"] = copies
    write_selection(root, chosen)
    return chosen


def _documents(root: Path, entry: FeedEntry) -> str | None:
    """Capture a release's page and, for a PDF-era release, its EN PDF; return the Raw capture of
    its Wayback first version when today's text is a later one (a Corrigendum box, a PDF uploaded
    after publication) and the Archive holds a copy from before the change."""
    page = _fetch(root, page_file(entry.code), PAGE_URL.format(code=entry.code), PAGE_PAUSE_SECONDS)
    if page is None:
        return None
    markup = page.path.read_text(encoding="utf-8")
    release = html_release(markup)
    if release is not None:
        # The feed's "(CORRIGENDUM <day>)" dates a correction; the page's box gives its time.
        # A box the feed does not date is left to the Adapter, which records it as a Gap.
        if entry.corrigendum is None:
            return None
        changed = corrigendum_time(release.corrigendum or "", entry.corrigendum)
        return _first_copy(root, entry, [form.format(code=entry.code) for form in PAGE_FORMS],
                           changed, f"{entry.code}.html", _uncorrected_page)
    link = pdf_link(markup, entry.code)
    if link is None:
        return None
    pdf = _fetch(root, pdf_file(entry.code), link, PAGE_PAUSE_SECONDS)
    if pdf is None or upload_time(link) <= entry.published:
        return None
    return _first_copy(root, entry, [link.split("?", 1)[0]], upload_time(link),
                       f"{entry.code.upper()}-EN.pdf", _whole_pdf)


def _first_copy(root: Path, entry: FeedEntry, urls: list[str], changed: datetime, name: str,
                complete: Callable[[bytes], bool]) -> str | None:
    """The first Archive capture of ``urls`` after publication and before ``changed``, saved.
    A redirect can serve a later capture than the one asked for: it counts only while it is
    still before the change."""
    rows = []
    for form, url in enumerate(urls):
        listing = capture_listing(root, url, listing_file(entry.code, form),
                                  start=f"{entry.published:%Y%m%d}", end=f"{changed:%Y%m%d}")
        rows += read_listing(root / listing)
    before = [row for row in first_of_each_content(sorted(rows, key=lambda row: row.timestamp))
              if entry.published <= row.time < changed]
    for row in before:
        copy = capture_copy(root, row.original, row.timestamp, name, digest=row.digest,
                            complete=complete)
        # A copy saved by an earlier run is reused unchecked by capture_copy: check it here.
        if (copy is not None and copy_time(copy.url) < changed
                and complete(read_copy(partial(load_capture, root), copy.locator))):
            return copy.locator
    return None


def _uncorrected_page(body: bytes) -> bool:
    """A copy that holds the whole release (up to its contact box) and no Corrigendum box yet:
    some captures are the site's error or busy pages."""
    try:
        release = html_release(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    return release is not None and release.corrigendum is None


def _whole_pdf(body: bytes) -> bool:
    try:
        pdf_text(body)
    except ValueError:
        return False
    return b"%%EOF" in body[-2048:]


def _original(root: Path, item: Mapping[str, Any], *, filtered: bool) -> None:
    """Capture one CIRCABC original whole or, for the sample, cut to the ten aggregates and the
    units read, under a URL that names the cut."""
    filename, url = original_file(item), CIRCABC.format(node=item["node"])
    cut = f"time={item['month']},coicop=ten-aggregates,unit=RCH_A+RCH_M+{index_unit(item['month'])}"
    if (root / filename).exists():
        prior = load_capture(root, filename)
        if prior.requested_url != url or (filtered and not prior.url.endswith(cut)):
            raise FileExistsError(f"{filename} holds {prior.url}")
        return
    response = httpx.get(url, timeout=300.0, follow_redirects=True,
                         headers={"User-Agent": "WorldReset-research/0.1 (source archive capture)"})
    response.raise_for_status()
    body = response.content
    if filtered:
        body = (_cut_workbook(body, item["month"]) if item["format"] == "xlsx"
                else _cut_eurobase(body, item["month"]))
    record_capture(root, filename, url, body, captured_at=datetime.now(UTC),
                   content_type=response.headers.get("content-type"),
                   final_url=f"{response.url}#filtered={cut}" if filtered else str(response.url))


def _cut_workbook(body: bytes, month: str) -> bytes:
    """The header row and the rows whose cells (either column) are one of the ten aggregates in a
    unit read; every kept row unchanged."""
    source = openpyxl.load_workbook(io.BytesIO(body), read_only=True)
    target = openpyxl.Workbook(write_only=True)
    out = target.create_sheet(source.worksheets[0].title)
    for number, row in enumerate(source.worksheets[0].iter_rows(values_only=True)):
        key = workbook_key(row[0]) if number else None
        if number == 0 or (key and key[0] == month.replace("-", "M") and key[3] in TEN
                           and key[1] in ("RCH_A", "RCH_M", index_unit(month))):
            out.append(list(row))
    source.close()
    stream = io.BytesIO()
    target.save(stream)
    return stream.getvalue()


def _cut_eurobase(body: bytes, month: str) -> bytes:
    """The header lines and the lines of ``month``'s ten aggregates in a unit read."""
    eurostat_month = month.replace("-", "M")
    units = ("RCH_A", "RCH_M", index_unit(month))
    ten = {"TOTAL" if code == "CP00" else code for code in TEN}
    kept = []
    for line in body.decode("utf-8").splitlines(keepends=True):
        parts = line.split()
        if "=" in line or line.startswith("END_OF") or (
                len(parts) >= 5 and parts[0] == eurostat_month and parts[1] in ten
                and parts[3] in units):
            kept.append(line)
    return "".join(kept).encode("utf-8")


def _fetch(root: Path, filename: str, url: str, pause: float) -> Any:
    """Capture ``url`` unless already retained, pausing before a request; None when the server
    has no such page (404: the Adapter records the missing file as a Gap)."""
    if (root / filename).exists():
        return load_capture(root, filename)
    time.sleep(pause)
    try:
        return capture_url(root, filename, url, timeout=120.0)
    except httpx.HTTPStatusError as error:
        if error.response.status_code != 404:
            raise
        print(f"404 {url}")
        return None
