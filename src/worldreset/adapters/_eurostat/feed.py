"""The euro-indicators listing's Atom feed: release codes, titles, summaries and publication times.

Each ``<entry>`` is one euro-indicator release: ``code`` (``2-17122025-ap``), ``title``,
``summary`` (the first lines of the release, cut by Eurostat) and ``published``, the release
time (11:00 Luxembourg, written in UTC). Pages 1-9 of 500 entries cover 2017 on.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime, timedelta
from typing import Any

ATOM = "{http://www.w3.org/2005/Atom}"
_PORTLET = "_estatsearchportlet_WAR_estatsearchportlet_INSTANCE_OaTpFrwlabNK_"
FEED_URL = (
    "https://ec.europa.eu/eurostat/news/euro-indicators?p_p_id=estatsearchportlet_WAR_"
    "estatsearchportlet_INSTANCE_OaTpFrwlabNK&p_p_lifecycle=2&p_p_state=normal&p_p_mode=view"
    "&p_p_resource_id=atom&p_p_cacheability=cacheLevelPage"
    f"&{_PORTLET}pageNumber={{page}}&{_PORTLET}pageSize=500&{_PORTLET}sort=lastUpdateDate"
    f"&{_PORTLET}collection=CAT_PREREL&{_PORTLET}priv_r_p_implicitModel=true"
)
_CODE = re.compile(r"code=([0-9A-Za-z_-]+)")
_FLASH = re.compile(r"^Euro area annual inflation\b", re.IGNORECASE)
_FINAL = re.compile(r"^Annual inflation\b.*\bin the euro area\b", re.IGNORECASE)
_GDP = re.compile(r"\bGDP\b")
_RATE = re.compile(r"(?:at|to)\s+(-?\d+(?:\.\d+)?)\s*%")


def parse_feed(body: bytes) -> list[dict[str, Any]]:
    """Every entry of one feed page; an entry without code, title or time raises ValueError."""
    root = ET.fromstring(body)
    if root.tag != f"{ATOM}feed":
        raise ValueError("not an Atom feed")
    entries = []
    for entry in root.iter(f"{ATOM}entry"):
        link = entry.find(f"{ATOM}link")
        href = link.get("href", "") if link is not None else ""
        found = _CODE.search(href) or _CODE.search(entry.findtext(f"{ATOM}id") or "")
        title = " ".join((entry.findtext(f"{ATOM}title") or "").split())
        published = entry.findtext(f"{ATOM}published")
        if not found or not title or not published:
            raise ValueError(f"feed entry without code, title or time: {href or title}")
        entries.append({
            "code": found.group(1).lower(), "title": html.unescape(title),
            "summary": html.unescape(" ".join((entry.findtext(f"{ATOM}summary") or "").split())),
            "published": datetime.fromisoformat(published).astimezone(UTC),
            "link": href,
        })
    return entries


def _month_before(day: date) -> str:
    previous = day.replace(day=1) - timedelta(days=1)
    return f"{previous.year}-{previous.month:02d}"


def hicp_release(title: str, day: date) -> tuple[str, str] | None:
    """(``FLS`` or ``FIN``, the reference month) for an HICP release title, else None.

    A flash ("Euro area annual inflation ...") is for the release month when released on the
    25th or later, else for the month before; a final ("Annual inflation ... in the euro area")
    is for the month before.
    """
    if _FLASH.search(title):
        return "FLS", (f"{day.year}-{day.month:02d}" if day.day >= 25 else _month_before(day))
    if _FINAL.search(title):
        return "FIN", _month_before(day)
    return None


def headline_rate(title: str) -> str | None:
    """The euro area annual rate a title prints ("... down to 1.9% ..." -> "1.9")."""
    found = _RATE.search(title)
    return found.group(1) if found else None


def gdp_estimate(title: str, day: date) -> str | None:
    """``t+30``, ``t+45`` or ``t+65`` for a GDP release, by days since its quarter's end."""
    if not _GDP.search(title) or not re.search(r"\b(GDP (up|down|stable)|GDP and employment)", title):
        return None
    quarter_end = date(day.year, ((day.month - 1) // 3) * 3 + 1, 1) - timedelta(days=1)
    days = (day - quarter_end).days
    return "t+30" if days <= 35 else "t+45" if days <= 55 else "t+65"
