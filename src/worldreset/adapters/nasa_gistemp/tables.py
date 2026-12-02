"""Reading GISTEMP's global table (GLB.Ts+dSST.txt and .csv) and its release-dates page."""

from __future__ import annotations

import html
import re
from datetime import date, datetime, time
from typing import Literal

from worldreset.core.time_rules import at_local, end_of_day

ZONE = "America/New_York"
TXT_TITLE = "GLOBAL Land-Ocean Temperature Index in 0.01 degrees Celsius"
CSV_TITLE = "Land-Ocean: Global Means"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")
_ABBR = {name[:3]: number for number, name in enumerate(MONTHS, 1)}


def _missing(cell: str) -> bool:
    return set(cell) == {"*"}


def read_txt(text: str) -> dict[str, int]:
    """{YYYY-MM: anomaly in 0.01 degC as printed} of the txt table; "****" months are left out.
    Both the v3 and the v4 files print this layout."""
    if TXT_TITLE not in text:
        raise ValueError("not the GISTEMP global land-ocean table")
    values: dict[str, int] = {}
    for line in text.splitlines():
        cells = line.split()
        if len(cells) < 13 or not re.fullmatch(r"\d{4}", cells[0]):
            continue
        for month, cell in enumerate(cells[1:13], 1):
            if not _missing(cell):
                values[f"{cells[0]}-{month:02d}"] = int(cell)
    if not values:
        raise ValueError("no rows in the table")
    return values


def read_csv(text: str) -> dict[str, int]:
    """The same from the csv, whose values are in degC with two decimals ("-.19", "1.08")."""
    if not text.lstrip().startswith(CSV_TITLE):
        raise ValueError("not the GISTEMP global land-ocean csv")
    values: dict[str, int] = {}
    for line in text.splitlines():
        cells = line.strip().split(",")
        if len(cells) < 13 or not re.fullmatch(r"\d{4}", cells[0]):
            continue
        for month, cell in enumerate(cells[1:13], 1):
            if not _missing(cell):
                values[f"{cells[0]}-{month:02d}"] = round(float(cell) * 100)
    if not values:
        raise ValueError("no rows in the csv")
    return values


def sources_line(text: str) -> str | None:
    """The txt's "sources:" line (GHCN-v4 1880-10/2026 + SST: ERSST v5 1880-10/2026)."""
    found = re.search(r"sources:\s*(.+)", text)
    return found.group(1).strip() if found else None


def latest(values: dict[str, int]) -> str:
    return max(values)


_RELEASE = re.compile(
    r"(Annual|" + "|".join(MONTHS) + r")\s+Release:\s*(?:[A-Za-z]+,?\s+)?"
    r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})"
    r"(?:,?\s*(\d{1,2}):(\d\d)\s*([AP])\.?M\.?)?"
    r"((?:(?!Release:)[^\n]){0,40})")


def release_times(markup: str) -> dict[str, tuple[datetime, Literal["exact", "day"]] | None]:
    """{data month YYYY-MM: (release time as UTC, precision)} from the release-dates page.

    "January Release: Wed, 11 Feb 2026, 11:00 AM EST" releases 2026-01; the "Annual Release"
    (in January) releases December of the year before. A line with a time is exact; one with a
    day only opens at the end of that day in New York. A line saying the release is postponed
    or its date to be determined maps to None.
    """
    text = re.sub(r"[ \t\xa0]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup)))
    found: dict[str, tuple[datetime, Literal["exact", "day"]] | None] = {}
    for match in _RELEASE.finditer(text):
        name, day, month, year, hour, minute, half, tail = match.groups()
        released = date(int(year), _ABBR[month[:3].title()], int(day))
        data_month = 12 if name == "Annual" else MONTHS.index(name) + 1
        data_year = released.year - 1 if name == "Annual" else released.year
        key = f"{data_year}-{data_month:02d}"
        if re.search(r"postpon|TBD|to be determined", tail, re.IGNORECASE):
            found[key] = None
        elif hour:
            clock = time((int(hour) % 12) + (12 if half == "P" else 0), int(minute))
            found[key] = (at_local(released, clock, ZONE), "exact")
        else:
            found[key] = (end_of_day(released, ZONE), "day")
    year = release_year(text)
    for match in re.finditer(r"(Annual|" + "|".join(MONTHS) + r") Release:((?:(?!Release:)[^\n]){0,60})", text):
        name, rest = match.groups()
        if year and not re.search(r"\d{4}", rest) and re.search(r"postpon|TBD|to be determined",
                                                                rest, re.IGNORECASE):
            month = 12 if name == "Annual" else MONTHS.index(name) + 1
            found[f"{year - 1 if name == 'Annual' else year}-{month:02d}"] = None
    return found


def release_year(text: str) -> int | None:
    """The year the page schedules ("... updates during 2026 on the dates given below")."""
    found = re.search(r"during (\d{4})", text)
    return int(found.group(1)) if found else None
