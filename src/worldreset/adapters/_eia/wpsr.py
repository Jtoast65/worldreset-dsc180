"""The Weekly Petroleum Status Report archive: its issues, their release days and release times.

The archive page (``petroleum/supply/weekly/archive/``) links every issue as
``archive/<YYYY>/<folder>/wpsr_<folder>.php`` (``.html`` before 2012). A regular issue's folder is
its release day, ``YYYY_MM_DD``; a folder ending ``_data`` (``2022_06_17_data``,
``2023_11_03_data``) is an issue released off schedule, named by its week ending, whose own page
says when it came out ("Release Date: November 15, 2023"). A regular issue's page is no evidence
of its release day: the page of ``2026_06_24`` says "Release Date: June 14, 2026" (a Sunday before
the week it covers ended) and that of ``2017_02_23`` says March 1, 2017.

The release schedule page (``schedule.php``) states the standard time, 10:30 a.m. Eastern on
Wednesday, "with the following exceptions": a table of alternate release dates and times.
"""

from __future__ import annotations

import html
import re
from datetime import date, datetime, time

ARCHIVE_URL = "https://www.eia.gov/petroleum/supply/weekly/archive/"
SCHEDULE_URL = "https://www.eia.gov/petroleum/supply/weekly/schedule.php"
STANDARD_TIME = time(10, 30)                  # Wednesday, "The standard release time and day"
_ISSUE_LINK = re.compile(r"archive/(\d{4})/(\d{4}_\d{2}_\d{2}(?:_data)?)/wpsr_\2\.(?:php|html)")
_MONTH_DAY_YEAR = re.compile(r"([A-Z][a-z]+)\.? (\d{1,2}), (\d{4})")
_CLOCK = re.compile(r"(\d{1,2}):(\d{2})\s*([ap])\.?\s*m\.?", re.IGNORECASE)


def text_of(markup: str) -> str:
    """Visible text of an HTML fragment, whitespace collapsed."""
    markup = re.sub(r"<(script|style)\b.*?</\1>", " ", markup, flags=re.DOTALL | re.IGNORECASE)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _long_date(text: str) -> date:
    """A day written out ("January 8, 2019") or abbreviated ("Jan. 8, 2019", "Sept. 8, 2019"):
    EIA's pages print both, and a schedule row is read with whatever it holds."""
    text = text.replace(".", "").replace("Sept ", "Sep ")
    for form in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text, form).date()   # noqa: DTZ007 (a day)
        except ValueError:
            continue
    raise ValueError(f"not a date: {text!r}")


def issue_url(folder: str) -> str:
    """The issue's archive folder; its page and ``csv/table<N>.csv`` files sit under it."""
    return f"{ARCHIVE_URL}{folder[:4]}/{folder}/"


def folder_day(folder: str) -> date:
    """The day a folder is named after: the release day of a regular issue, the week ending of
    an ``_data`` issue."""
    year, month, day = folder.removesuffix("_data").split("_")
    return date(int(year), int(month), int(day))


def is_off_schedule(folder: str) -> bool:
    return folder.endswith("_data")


def issue_folders(archive_html: str) -> list[str]:
    """Every issue folder the archive page links, in day order (each once)."""
    return sorted({folder for _, folder in _ISSUE_LINK.findall(archive_html)},
                  key=lambda folder: (folder_day(folder), folder))


def regular_release_days(archive_html: str) -> list[date]:
    """The release days of the regular issues, ascending. An off-schedule issue came out together
    with a regular one (2022-06-29, 2023-11-15), so leaving it out loses no release day."""
    return sorted({folder_day(folder) for folder in issue_folders(archive_html)
                   if not is_off_schedule(folder)})


def stated_release_day(issue_page_html: str) -> date | None:
    """The "Release Date: <Month D, YYYY>" an issue's own page states, or None (read only for an
    off-schedule issue: see the module docstring)."""
    match = re.search(r"Release Date:\s*" + _MONTH_DAY_YEAR.pattern, text_of(issue_page_html))
    return _long_date(" ".join((match.group(1), match.group(2) + ",", match.group(3)))) if match else None


def schedule_exceptions(schedule_html: str) -> dict[date, time]:
    """The alternate release dates and times a copy of ``schedule.php`` lists.

    Each row of its table holds the week ending, the alternate release date, the day name, the
    time (e.g. "12:00 p.m.") and the holiday; a row is read when it holds two dates and a time.
    The 2017 copies list "11:00 a.m." Thursday releases, the 2025-26 page "12:00 p.m.".
    """
    out: dict[date, time] = {}
    for row in re.findall(r"<tr\b.*?</tr>", schedule_html, flags=re.DOTALL | re.IGNORECASE):
        text = text_of(row)
        days = [_long_date(f"{m.group(1)} {m.group(2)}, {m.group(3)}")
                for m in _MONTH_DAY_YEAR.finditer(text)]
        clock = _CLOCK.search(text)
        if len(days) < 2 or not clock:
            continue
        hour = int(clock.group(1)) % 12 + (12 if clock.group(3).lower() == "p" else 0)
        out[days[1]] = time(hour, int(clock.group(2)))
    return out


def schedule_states_standard_time(schedule_html: str) -> bool:
    """Whether a copy states the standard rule (10:30 a.m. Eastern on Wednesday)."""
    text = text_of(schedule_html).lower()
    return "10:30 a.m." in text and "wednesday" in text
