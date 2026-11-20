"""BLS release days, read from a copy of one of BLS's news release archive pages.

``https://www.bls.gov/bls/news-release/cpi.htm`` (Consumer Price Index: PCPI, PCPIX) and
``.../empsit.htm`` (Employment Situation: EMPLOY, RUC) list every release of a program as one
``<li>`` per reference month, "September 2025 Consumer Price Index", linking the release files.
Each file is named by its release day (``cpi_10242025.htm``: released 2025-10-24), so the earliest
day named for a month is that month's first release; a reissue is named by a later day. bls.gov
refuses scripts, so the Adapter reads Wayback copies of these pages.

What the pages do that this reader answers:

- The empsit page keeps the next scheduled releases in an HTML comment ("October 2026 Employment
  Situation", ``empsit_11062026.htm``, on the copy of 2026-11-01, five days before that release).
  A schedule is not a release: comments are dropped before reading.
- A month that was never released has a line without a file: "October 2025 Consumer Price Index
  – Not published because of 2025 lapse in federal government appropriations". It is kept as
  ``not_published`` so the Records of that hole can cite it.
- Releases before May 1999 are named with a two-digit year (``cpi_051499.txt``), which this
  reader does not take: those months are not dated, and a vintage whose newest month is one of
  them is a Gap. The backfill starts in 2016.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import date

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_ITEM = re.compile(r"<li>(.*?)</li>", re.DOTALL)
_TAG = re.compile(r"<[^>]+>")
_REFERENCE = re.compile(rf"({'|'.join(MONTHS)}) (\d{{4}}) ")


@dataclass(frozen=True)
class ReleaseArchive:
    """What one copy of a program's archive page says, by reference month (``YYYY-MM``)."""

    url: str                            # the copy read (a Wayback copy URL)
    first_release: dict[str, date]      # the day of the month's first release
    not_published: dict[str, str]       # BLS's line saying the month was not published


def read_archive(page: str, program: str, url: str) -> ReleaseArchive:
    """Read the archive page of ``program`` (``cpi`` or ``empsit``), copied from ``url``."""
    release_file = re.compile(rf"/{program}_(\d{{2}})(\d{{2}})(\d{{4}})\.(?:htm|pdf|txt)\"")
    first: dict[str, date] = {}
    missing: dict[str, str] = {}
    for item in _ITEM.findall(_COMMENT.sub("", page)):
        text = " ".join(html.unescape(_TAG.sub("", item)).split())
        reference = _REFERENCE.match(text)
        if reference is None:
            continue
        month = f"{reference[2]}-{MONTHS.index(reference[1]) + 1:02d}"
        named = release_file.search(item)
        if named is not None:
            day = date(int(named[3]), int(named[1]), int(named[2]))
            first[month] = min(day, first.get(month, day))
        elif "Not published" in text:
            missing[month] = text
    return ReleaseArchive(url, first, missing)
