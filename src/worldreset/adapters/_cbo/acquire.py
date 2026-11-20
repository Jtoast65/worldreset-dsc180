"""Capture the Wayback copies of CBO's projection workbooks and their reports' pages; write
selection.json (both Sources).

A selection names the files by vintage (``{"vintages": ["2019-08"]}``); ``FILES`` holds every
URL each file of 2017-2026 has had. For each file, the CDX listing of each URL's folder (by
prefix, from 2017 to ``listed_to``, today when the selection does not name it) is saved, and each
pick (``copies.picks``: the first capture of every content) is captured through the shared
Wayback module, keeping only copies that are whole workbooks. The first copy's Contents sheet
names its report's publication id; the listing of ``https://www.cbo.gov/publication/<id>`` and
the first whole copy of that page are saved too: the page prints the report's day.

The output selection lists, per file, its ``urls``, ``listings``, ``copies`` (first capture
first) and ``unread`` (picks the Archive would not serve whole, with the reason), and per report
its ``listing`` and ``page``. The Adapter checks all of it again.

    uv run python scripts/acquire-samples.py --source cbo-projections-archive-budget --raw-root samples
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Mapping
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from worldreset.adapters._cbo.copies import LISTED_FROM, file_token, folder_prefix, picks
from worldreset.adapters._cbo.workbook import first_sheet_texts, open_book, publication_id
from worldreset.adapters.capture import load_capture, write_selection
from worldreset.adapters.wayback import (
    CdxRow,
    capture_copy,
    capture_listing,
    copy_url,
    first_of_each_content,
    read_copy,
    read_listing,
)

PUBLICATION_URL = "https://www.cbo.gov/publication/{id}"
_SITE = "https://www.cbo.gov/"
_RECURRING = f"{_SITE}sites/default/files/recurringdata/"

# Every URL each file has had, from the Wayback copy of 2026-10-16 22:18:48 UTC of
# https://www.cbo.gov/data/budget-economic-data (file names before 2022-05 are irregular), plus
# the older URLs that copy no longer links: 51118-2018-04 first lived under ``?file=2018-07/``
# (captured 2018-09-10, before the ``2019-01/`` re-upload), and 51135-2018-04 and -2018-08 under
# ``?file=2018-06/`` and ``?file=2018-08/`` (captured a month before the plain folder). Each URL
# is listed by its folder's prefix, so 51135-2017-06's original ``...economicprojections.xlsx``
# comes with the ``...economicprojections2.xlsx`` the page links. Checked for 2017-01..2026-08;
# a vintage outside this table is refused rather than guessed.
_NEW_NAMES = {"51118": "Budget-Projections", "51135": "Economic-Projections"}
FILES: dict[str, dict[str, tuple[str, ...]]] = {
    "51118": {
        "2017-01": (f"{_RECURRING}51118-2017-01-budgetprojections.xlsx",),
        "2017-06": (f"{_RECURRING}51118-2017-06-budgetprojections.xlsx",),
        "2018-04": (f"{_SITE}system/files?file=2018-07/51118-2018-04-budgetprojections.xlsx",
                    f"{_SITE}system/files/2019-01/51118-2018-04-budgetprojections.xlsx"),
        "2019-01": (f"{_SITE}system/files/2019-01/51118-2019-01-budgetprojections.xlsx",),
        "2019-05": (f"{_SITE}system/files/2019-05/51118-2019-05-budgetprojections_0.xlsx",),
        "2019-08": (f"{_SITE}system/files/2019-08/51118-2019-08-budgetprojections_3.xlsx",),
        "2020-01": (f"{_SITE}system/files/2020-01/51118-2020-01-budgetprojections_0.xlsx",),
        "2020-03": (f"{_SITE}system/files/2020-03/51118-2020-03-budgetprojections.xlsx",),
        "2020-09": (f"{_SITE}system/files/2020-09/51118-2020-09-budgetprojections.xlsx",),
        "2021-02": (f"{_SITE}system/files/2021-02/51118-2021-02-11-budgetprojections.xlsx",),
        "2021-07": (f"{_SITE}system/files/2021-07/51118-2021-07-budgetprojections.xlsx",),
        **{vintage: (f"{_SITE}system/files/{vintage}/51118-{vintage}-Budget-Projections.xlsx",)
           for vintage in ("2022-05", "2023-02", "2023-05", "2024-02", "2024-06", "2025-01", "2026-02")},
    },
    "51135": {
        "2017-01": (f"{_RECURRING}51135-2017-01-economicprojections.xlsx",),
        "2017-06": (f"{_RECURRING}51135-2017-06-economicprojections2.xlsx",),
        "2018-04": (f"{_SITE}system/files?file=2018-06/51135-2018-04-economicprojections_0.xlsx",
                    f"{_SITE}system/files/2018-06/51135-2018-04-economicprojections_0.xlsx"),
        "2018-08": (f"{_SITE}system/files?file=2018-08/51135-2018-08-economicprojections.xlsx",
                    f"{_SITE}system/files/2018-08/51135-2018-08-economicprojections.xlsx"),
        "2019-01": (f"{_SITE}system/files/2019-01/51135-2019-01-economicprojections.xlsx",),
        "2019-08": (f"{_SITE}system/files/2019-08/51135-2019-08-economicprojections_1.xlsx",),
        "2020-01": (f"{_SITE}system/files/2020-01/51135-2020-01-economicprojections_0.xlsx",),
        **{vintage: (f"{_SITE}system/files/{vintage}/51135-{vintage}-economicprojections.xlsx",)
           for vintage in ("2020-07", "2021-02", "2021-07")},
        **{vintage: (f"{_SITE}system/files/{vintage}/51135-{vintage}-Economic-Projections.xlsx",)
           for vintage in ("2022-05", "2023-02", "2023-07", "2023-12", "2024-02", "2024-06",
                           "2025-01", "2025-09", "2026-02")},
    },
}


def acquire_family(raw_root: Path, selection: Mapping[str, Any], family: str) -> dict[str, Any]:
    """Save every listing, copy and report page the selection's ``vintages`` need (module
    docstring) and write the selection. A rerun reuses every saved file."""
    root = Path(raw_root)
    chosen = dict(selection)
    listed_to = chosen.setdefault("listed_to", f"{datetime.now(UTC):%Y%m%d}")
    unknown = [vintage for vintage in chosen["vintages"] if vintage not in FILES[family]]
    if unknown:
        raise ValueError(f"no URLs known for {family} vintages {unknown}: add them to FILES")
    files = [_acquire_file(root, family, vintage, listed_to) for vintage in chosen["vintages"]]
    reports: dict[str, dict[str, str | None]] = {}
    for entry in files:
        if not entry["copies"]:
            continue                    # the Adapter's Gap: no whole copy
        first = read_copy(partial(load_capture, root), entry["copies"][0])
        book = open_book(first)
        number = str(publication_id(first_sheet_texts(book)))
        book.close()
        if number not in reports:
            reports[number] = _acquire_report(root, number, listed_to)
    chosen.update(files=files, reports=reports)
    write_selection(root, chosen)
    return chosen


def _acquire_file(root: Path, family: str, vintage: str, listed_to: str) -> dict[str, Any]:
    urls = FILES[family][vintage]
    listings = [capture_listing(root, prefix, _listing_name(prefix, listed_to),
                                start=LISTED_FROM, end=listed_to, prefix=True)
                for prefix in dict.fromkeys(folder_prefix(url, family, vintage) for url in urls)]
    rows = [row for name in listings for row in read_listing(root / name)]
    copies: list[str] = []
    unread: list[dict[str, str]] = []
    for row in picks(rows, family, vintage):
        problems: list[str] = []

        def whole(body: bytes, problems: list[str] = problems) -> bool:
            if not whole_workbook(body):
                problems.append("not_a_whole_workbook")
                return False
            return True

        copy = capture_copy(root, row.original, row.timestamp, f"{file_token(family, vintage)}.xlsx",
                            digest=row.digest, complete=whole)
        if copy is None:
            unread.append({"copy": copy_url(row.timestamp, row.original),
                           "problem": problems[0] if problems else "not_served"})
        else:
            copies.append(copy.locator)
    # A redirect can send two picks one capture; locators name the capture served, so sorting
    # them sorts the copies by capture time.
    return {"vintage": vintage, "urls": list(urls), "listings": listings,
            "copies": sorted(set(copies)), "unread": unread}


def _acquire_report(root: Path, number: str, listed_to: str) -> dict[str, str | None]:
    """The listing of the report's page and its first whole copy (None when there is none)."""
    url = PUBLICATION_URL.format(id=number)
    listing = capture_listing(root, url, f"wayback/cdx/publication-{number}-{LISTED_FROM}-{listed_to}.json",
                              start=LISTED_FROM, end=listed_to)
    rows: list[CdxRow] = read_listing(root / listing)
    for row in first_of_each_content(rows):
        page = capture_copy(root, row.original, row.timestamp, f"publication-{number}.html",
                            digest=row.digest, complete=whole_page)
        if page is not None:
            return {"listing": listing, "page": page.locator}
    return {"listing": listing, "page": None}


def whole_workbook(body: bytes) -> bool:
    """An xlsx the crawler did not cut: a zip whose every member reads (a cut copy loses its
    central directory or fails a CRC; some stop at exactly 1 MiB or 5 MiB and still match
    their CDX digest)."""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            return archive.testzip() is None and "[Content_Types].xml" in archive.namelist()
    except zipfile.BadZipFile:
        return False


def whole_page(body: bytes) -> bool:
    """An HTML page that reaches its closing tag."""
    return b"</html>" in body[-4096:].lower()


def _listing_name(prefix: str, listed_to: str) -> str:
    folder = re.sub(r"[^a-z0-9]+", "-", prefix.removeprefix(_SITE).lower()).strip("-")
    return f"wayback/cdx/{folder}-{LISTED_FROM}-{listed_to}.json"
