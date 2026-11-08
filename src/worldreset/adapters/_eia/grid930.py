"""Read EIA-930 hourly and daily electricity data (the Hourly Electric Grid Monitor).

Two file families hold it, both today's snapshot of every hour since July 2015:

- the Grid Monitor workbook of one balancing authority or region (``<BA>.xlsx``,
  ``Region_<code>.xlsx``, ``Region_US48.xlsx``), whose sheets ``Published Hourly Data`` and
  ``Published Daily Data`` hold the hourly values and EIA's own daily totals;
- the six-month CSV files of all balancing authorities, ``EIA930_<FAMILY>_<YYYY>_<Jan_Jun|Jul_Dec>.csv``
  for the families BALANCE (demand, generation, interchange), INTERCHANGE (flows between
  authorities) and SUBREGION (demand of sub-areas).

``hourly_rows`` (a workbook) and ``balance_rows`` (a BALANCE file) give the same ``HourlyRow``, so
an hourly series can be fed from either with this code. Times are the end of each hour, as both
families print them. ``day_hours`` gives the hours a daily total sums; ``respondent_lives`` reads
the days each balancing authority reported from EIA's reference tables.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

HOURLY_SHEET = "Published Hourly Data"
DAILY_SHEET = "Published Daily Data"
SIX_MONTH_FAMILIES = ("BALANCE", "INTERCHANGE", "SUBREGION")
# The zones the daily sheet's "Time zone" names (Arizona keeps standard time all year).
TIME_ZONES = {"Eastern": "America/New_York", "Central": "America/Chicago", "Mountain": "America/Denver",
              "Pacific": "America/Los_Angeles", "Arizona": "America/Phoenix"}
# The first columns each six-month family starts with; a file that does not is not read.
SIX_MONTH_HEADERS = {
    "BALANCE": ("Balancing Authority", "Data Date", "Hour Number", "Local Time at End of Hour",
                "UTC Time at End of Hour"),
    "INTERCHANGE": ("Balancing Authority", "Data Date", "Hour Number",
                    "Directly Interconnected Balancing Authority"),
    "SUBREGION": ("Balancing Authority", "Data Date", "Hour Number", "Sub-Region"),
}


@dataclass(frozen=True)
class HourlyRow:
    respondent: str              # a balancing authority (CISO), a region (CAL) or US48
    utc_end: datetime            # the end of the hour, UTC
    local_date: date             # the file's local date (a fixed UTC-5 for MISO, LGEE: see day_hours)
    demand: float | None         # MW (an hour's average, so also MWh), as published
    imputed: float | None        # EIA's imputed demand, when it replaced a missing or bad value
    adjusted: float | None       # EIA's adjusted demand


@dataclass(frozen=True)
class DailyRow:
    respondent: str
    local_date: date
    time_zone: str               # EIA's name, a key of TIME_ZONES
    demand: float | None         # MWh, EIA's daily total
    demand_forecast: float | None


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip().replace(",", "")
    return float(text) if text else None


def _day(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    month, day, year = (int(part) for part in str(value).strip().split()[0].split("/"))
    return date(year, month, day)


def _columns(header: tuple, needed: tuple[str, ...]) -> dict[str, int]:
    names = [str(name).strip() if name is not None else "" for name in header]
    missing = [name for name in needed if name not in names]
    if missing:
        raise ValueError(f"columns missing: {missing}")
    return {name: names.index(name) for name in names if name}


def _rows(book: Any, sheet: str) -> Iterator[tuple]:
    if sheet not in book.sheetnames:
        raise ValueError(f"no sheet {sheet!r}")
    return book[sheet].iter_rows(values_only=True)


def hourly_rows(book: Any) -> list[HourlyRow]:
    """Every hour of a Grid Monitor workbook (an openpyxl workbook). A region's sheet has no
    imputed or adjusted columns; those values are then None."""
    rows = _rows(book, HOURLY_SHEET)
    header = next(rows)
    first = str(header[0]).strip()
    index = _columns(header, (first, "UTC time", "Local date", "Demand"))
    out = []
    for row in rows:
        if not row or row[0] in (None, "") or row[index["UTC time"]] is None:
            continue
        stamp = row[index["UTC time"]]
        if not isinstance(stamp, datetime):
            raise TypeError(f"UTC time {stamp!r} is not a date-time")
        out.append(HourlyRow(str(row[0]).strip(), stamp.replace(tzinfo=UTC), _day(row[index["Local date"]]),
                             _number(row[index["Demand"]]),
                             _number(row[index["Imputed demand"]]) if "Imputed demand" in index else None,
                             _number(row[index["Adjusted demand"]]) if "Adjusted demand" in index else None))
    return out


def daily_rows(book: Any) -> list[DailyRow]:
    """EIA's daily totals from a Grid Monitor workbook's ``Published Daily Data`` sheet."""
    rows = _rows(book, DAILY_SHEET)
    header = next(rows)
    first = str(header[0]).strip()
    index = _columns(header, (first, "Local date", "Time zone", "Demand"))
    out = []
    for row in rows:
        if not row or row[0] in (None, "") or row[index["Local date"]] is None:
            continue
        zone = str(row[index["Time zone"]]).strip()
        if zone not in TIME_ZONES:
            raise ValueError(f"unknown time zone {zone!r}")
        out.append(DailyRow(str(row[0]).strip(), _day(row[index["Local date"]]), zone,
                            _number(row[index["Demand"]]),
                            _number(row[index["Demand forecast"]]) if "Demand forecast" in index else None))
    return out


def day_hours(day: DailyRow, by_end: Mapping[datetime, HourlyRow]) -> list[HourlyRow]:
    """The hours EIA's daily total of ``day`` sums, from hours keyed by their UTC end: those of the
    local day in prevailing time of the zone the daily sheet names (23 or 25 on clock-change days).
    Not the hourly sheet's ``Local date``: MISO and LGEE date their hours on a fixed UTC-5 all
    year, yet their daily totals cover the New York day, like every other Eastern respondent's
    (checked on every day 2017-01..2026-08 of eight workbooks)."""
    zone = ZoneInfo(TIME_ZONES[day.time_zone])
    start = datetime.combine(day.local_date, time(0), zone).astimezone(UTC)
    end = datetime.combine(day.local_date + timedelta(1), time(0), zone).astimezone(UTC)
    ends = (start + timedelta(hours=n) for n in range(1, (end - start) // timedelta(hours=1) + 1))
    return [by_end[stamp] for stamp in ends if stamp in by_end]


def respondent_lives(book: Any) -> dict[str, tuple[date, date]]:
    """The first and last day of each respondent, keyed by its workbook name, from EIA's reference
    tables (an openpyxl workbook): a balancing authority from its activation date through the day
    before its retirement date (the first day it no longer reports, as its daily sheet shows),
    unbounded when a date is blank; a region (``Region_<code>``) unbounded."""
    rows = _rows(book, "BAs")
    index = _columns(next(rows), ("BA Code", "Activation Date", "Retirement Date"))
    lives = {}
    for row in rows:
        if not row or not row[index["BA Code"]]:
            continue
        active, retired = row[index["Activation Date"]], row[index["Retirement Date"]]
        lives[str(row[index["BA Code"]]).strip()] = (
            _day(active) if active else date.min, _day(retired) - timedelta(1) if retired else date.max)
    rows = _rows(book, "Regions")
    index = _columns(next(rows), ("Region/Country Code",))
    for row in rows:
        if row and row[index["Region/Country Code"]]:
            lives[f"Region_{str(row[index['Region/Country Code']]).strip()}"] = (date.min, date.max)
    return lives


def _utc(text: str) -> datetime:
    """"01/01/2025 7:00:00 AM" (a six-month file's UTC end of hour)."""
    day, clock, half = text.strip().split()
    hour, minute, _ = (int(part) for part in clock.split(":"))
    hour = hour % 12 + (12 if half.upper() == "PM" else 0)
    return datetime.combine(_day(day), datetime.min.time(), UTC).replace(hour=hour, minute=minute)


def six_month_header(family: str, first_line: str) -> list[str]:
    """The header of a six-month file, checked against its family's first columns."""
    header = next(csv.reader(io.StringIO(first_line)))
    if tuple(header[:len(SIX_MONTH_HEADERS[family])]) != SIX_MONTH_HEADERS[family]:
        raise ValueError(f"not a {family} file header")
    return header


def balance_rows(text: str) -> Iterator[HourlyRow]:
    """The hourly demand rows of a six-month BALANCE file's text."""
    reader = csv.reader(io.StringIO(text))
    header = six_month_header("BALANCE", ",".join(f'"{name}"' for name in next(reader)))
    index = {name: position for position, name in enumerate(header)}
    for row in reader:
        if not row or not row[0].strip():
            continue
        yield HourlyRow(row[0].strip(), _utc(row[index["UTC Time at End of Hour"]]),
                        _day(row[index["Data Date"]]), _number(row[index["Demand (MW)"]]),
                        _number(row[index["Demand (MW) (Imputed)"]]),
                        _number(row[index["Demand (MW) (Adjusted)"]]))
