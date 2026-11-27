"""The day a CBO report was published, as the Archive's copy of its page prints it.

CBO's report pages (``https://www.cbo.gov/publication/<id>``) state the release in a meta tag,
``article:published_time`` (until early 2018, with the minute: "2017-01-24T10:01:16-05:00") or
``book:release_date`` (later: "Fri, 01/17/2025 - 12:00"), or in the page's display date (from
mid-2018: ``field--name-field-display-date`` ... ``<time datetime="2018-08-13T12:00:00Z">August
13, 2018</time>``; the related reports listed below it have other dates in other fields). The
noon of the later forms is a placeholder, so only the day is used, as a day in New York. A page
that states no day, or two different days, gives None.
"""

from __future__ import annotations

import re
from datetime import date, datetime

_PUBLISHED = re.compile(rb'<meta property="article:published_time" content="([^"]+)"')
_RELEASED = re.compile(rb'<meta property="book:release_date" content="[A-Za-z]{3}, (\d{2})/(\d{2})/(\d{4})')
_DISPLAYED = re.compile(rb'field--name-field-display-date[^>]*>\s*<time datetime="(\d{4})-(\d{2})-(\d{2})T')


def report_day(page: bytes) -> date | None:
    days = {datetime.fromisoformat(match.decode()).date() for match in _PUBLISHED.findall(page)}
    days |= {date(int(year), int(month), int(day)) for month, day, year in _RELEASED.findall(page)}
    days |= {date(int(year), int(month), int(day)) for year, month, day in _DISPLAYED.findall(page)}
    return days.pop() if len(days) == 1 else None
