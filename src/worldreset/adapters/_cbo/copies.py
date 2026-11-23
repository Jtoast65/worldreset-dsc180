"""Which Wayback copies of one CBO file to read: the same picks in acquire and in the Adapter.

A file's captures come from the prefix listings of the folders it has lived in (``FILES`` in
``acquire.py``): one listing per folder, from the start of 2017 to the day the listing was made.
A prefix listing also holds other URLs (cut-off names, 404 pages, ``.xlsx.76``), so only the rows
whose URL ends in ``.xlsx`` and names the file (``51118-2019-08``) count.

The picks are the first capture of each run of equal content at each URL, merged by time, keeping
only content not picked before at any URL. A file that moved between URLs (51118-2018-04 under
``?file=2018-07/`` then ``2019-01/``) or was reposted under a second name (51135-2017-06's
``...projections2.xlsx``) is one file, and a later capture of an older URL repeats content already
picked, which is no new version.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

from worldreset.adapters.wayback import CdxRow, first_of_each_content

LISTED_FROM = "20170101"        # before the first report the Sources cover (2017-01-24)
_WORKBOOK = re.compile(r"\.xlsx(?:\?[^/]*)?$", re.IGNORECASE)


def file_token(family: str, vintage: str) -> str:
    """``51118-2019-08``: what every URL of the file holds."""
    return f"{family}-{vintage}"


def folder_prefix(url: str, family: str, vintage: str) -> str:
    """The prefix to list one URL's folder by: the URL up to and including the file's token."""
    token = file_token(family, vintage)
    return url[:url.index(token) + len(token)]


def picks(rows: Iterable[CdxRow], family: str, vintage: str) -> list[CdxRow]:
    """The captures to read, in time order (module docstring). ``rows`` from every listing of the
    file, in any order."""
    token = file_token(family, vintage)
    by_url: dict[str, list[CdxRow]] = {}
    for row in sorted(rows, key=lambda row: row.timestamp):
        if row.original is not None and token in row.original and _WORKBOOK.search(row.original):
            by_url.setdefault(row.original, []).append(row)
    merged = sorted((row for url_rows in by_url.values() for row in first_of_each_content(url_rows)),
                    key=lambda row: (row.timestamp, row.original or ""))
    seen: set[str] = set()
    kept: list[CdxRow] = []
    for row in merged:
        if row.digest not in seen:
            seen.add(row.digest)
            kept.append(row)
    return kept


def listing_range(listing_url: str) -> tuple[datetime, datetime]:
    """The first and last instant a saved CDX listing covers, from its request's ``from`` and
    ``to`` days (UTC). The Adapter checks a listing covers the report day and every copy read."""
    query = parse_qs(urlsplit(listing_url).query)
    start = datetime.strptime(query["from"][0] + "+0000", "%Y%m%d%z")
    end = datetime.strptime(query["to"][0] + "235959+0000", "%Y%m%d%H%M%S%z")
    return start.astimezone(UTC), end.astimezone(UTC)
