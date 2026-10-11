"""Shared rounding rules for the precise-replay time model (2026-10-06).

``available_at`` estimates when a Record's information first became public: an exact
public instant when the Source or its release mechanism provides one; otherwise the
last moment of the known day (or month, or quarter) in the Source's local zone. The
replay is precise to the day: an error inside the day is accepted, an early reveal
across a day boundary is not. Capture time is the last resort.
"""

from __future__ import annotations

import calendar
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

LAST_MOMENT = time(23, 59, 59, 999_999)


def end_of_day(day: date, zone: str) -> datetime:
    """The last microsecond of ``day`` in ``zone``, as UTC."""
    return datetime.combine(day, LAST_MOMENT, ZoneInfo(zone)).astimezone(UTC)


def end_of_month(year: int, month: int, zone: str) -> datetime:
    return end_of_day(date(year, month, calendar.monthrange(year, month)[1]), zone)


def end_of_quarter(year: int, quarter: int, zone: str) -> datetime:
    return end_of_month(year, quarter * 3, zone)


def at_local(day: date, clock: time, zone: str, *, plus: timedelta = timedelta()) -> datetime:
    """A documented local clock time on ``day`` (e.g. a scheduled release), as UTC."""
    return (datetime.combine(day, clock, ZoneInfo(zone)) + plus).astimezone(UTC)
