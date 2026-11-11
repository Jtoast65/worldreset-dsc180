"""Eurostat's euro-indicators Atom feed: the release list, and which releases are GDP releases.

Each ``<entry>`` holds a release's code (``product?code=2-30042025-ap``), title, summary and
``<published>`` (11:00 Luxembourg, written in UTC). A GDP release's title starts with "GDP"
("GDP up by 0.1% ...", "GDP and employment both up ..."); titles that only mention GDP ("deficit
at 3.0% of GDP") are not GDP releases. Its estimate follows from the days since the quarter end.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from xml.etree import ElementTree

ATOM = "{http://www.w3.org/2005/Atom}"
_GDP_TITLE = re.compile(r"^(?:Euro area )?GDP\b", re.IGNORECASE)
_CODE = re.compile(r"[?&]code=([^&#]+)")


def parse_feed(body: bytes) -> list[dict]:
    """Every entry of one feed page: code, title, summary, published (UTC) and link."""
    root = ElementTree.fromstring(body)
    if root.tag != f"{ATOM}feed":
        raise ValueError("not an Atom feed")
    entries = []
    for entry in root.iter(f"{ATOM}entry"):
        link = next((node.get("href") for node in entry.iter(f"{ATOM}link")
                     if node.get("rel", "alternate") == "alternate"), None) or ""
        published = datetime.fromisoformat(
            entry.findtext(f"{ATOM}published") or "").astimezone(UTC)
        code = _CODE.search(link)
        entries.append({"code": code.group(1) if code else None,
                        "title": " ".join((entry.findtext(f"{ATOM}title") or "").split()),
                        "summary": " ".join((entry.findtext(f"{ATOM}summary") or "").split()),
                        "published": published, "link": link})
    return entries


def _quarter_end_before(day: date) -> date:
    first_of_quarter = date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
    return first_of_quarter - timedelta(days=1)


def gdp_estimate(title: str, published_day: date) -> str | None:
    """"t+30", "t+45" or "t+65" for a GDP release, from the days since the last quarter end;
    None for any other release."""
    if not _GDP_TITLE.match(title.strip()):
        return None
    days = (published_day - _quarter_end_before(published_day)).days
    return "t+30" if days <= 35 else "t+45" if days <= 55 else "t+65"
