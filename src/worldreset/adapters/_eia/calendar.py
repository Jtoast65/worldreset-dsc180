"""U.S. federal holidays and business days, as the EIA weekly release rules use them.

Holidays are the eleven federal holidays (Juneteenth from 2021), moved to the Friday before or
the Monday after when they fall on a weekend, Inauguration Day (EIA works in the Washington, DC
area), and the whole-day closures of federal offices by executive order inside the replay window.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from functools import cache
from typing import Any

# Federal offices closed for the whole day by executive order (or a national day of mourning).
EXECUTIVE_CLOSURES = frozenset({
    date(2018, 12, 5), date(2018, 12, 24), date(2019, 12, 24), date(2020, 12, 24),
    date(2024, 12, 24), date(2025, 1, 9), date(2025, 12, 24), date(2025, 12, 26),
})


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta((weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    last = (date(year, month + 1, 1) if month < 12 else date(year + 1, 1, 1)) - timedelta(1)
    return last - timedelta((last.weekday() - weekday) % 7)


def _observed(day: date) -> date:
    return day - timedelta(1) if day.weekday() == 5 else day + timedelta(1) if day.weekday() == 6 else day


@cache
def federal_holidays(year: int) -> frozenset[date]:
    """The days federal offices are closed in ``year`` (an observed New Year's Day may fall on the
    31 December before it, so the next year's is included when it does)."""
    days = {_observed(date(year, 1, 1)), _nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3),
            _last_weekday(year, 5, 0), _observed(date(year, 7, 4)), _nth_weekday(year, 9, 0, 1),
            _nth_weekday(year, 10, 0, 2), _observed(date(year, 11, 11)), _nth_weekday(year, 11, 3, 4),
            _observed(date(year, 12, 25))}
    if year >= 2021:
        days.add(_observed(date(year, 6, 19)))
    if year % 4 == 1:
        # Inauguration Day is a holiday for federal employees in the Washington, DC area, EIA
        # included (5 U.S.C. 6103(c)); on a Sunday it moves to Monday the 21st, on a Saturday it
        # is not moved. EIA shifted its releases for it: the WPSR of 2021-01-22 came out a Friday.
        inauguration = date(year, 1, 20)
        days.add(inauguration + timedelta(1) if inauguration.weekday() == 6 else inauguration)
    days.add(_observed(date(year + 1, 1, 1)))
    return frozenset(day for day in days | EXECUTIVE_CLOSURES if day.year == year)


def is_business_day(day: date) -> bool:
    return day.weekday() < 5 and day not in federal_holidays(day.year)


def nth_business_day_from(day: date, n: int) -> date:
    """The ``n``-th business day on or after ``day`` (``n=1``: ``day`` itself when it is one)."""
    if n < 1:
        raise ValueError("n starts at 1")
    while True:
        if is_business_day(day):
            n -= 1
            if not n:
                return day
        day += timedelta(1)


def selected_days(selection: Mapping[str, Any]) -> tuple[date, date]:
    """The inclusive ``start_day`` .. ``end_day`` a selection names."""
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    if end < start:
        raise ValueError("end_day is before start_day")
    return start, end
