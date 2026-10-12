"""The selection both Reddit Sources read: subreddits and a range of UTC days, or a list of parts.

A selection is one part, ``{"subreddits": [...], "start_day": "...", "end_day": "..."}``, or
``{"parts": [part, ...]}``, so one run can read, say, one subreddit on a day in 2019 and two
others on two days in 2026. Each (subreddit, day) is one stream of API pages of the Source's
kind. There is no ``kinds`` key: each Source reads one kind (``reddit-submissions`` submissions,
``reddit-comment-bundles`` comments), and a key a part does not know is refused, so a selection
written for another Source fails loudly instead of reading something else.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

PART_KEYS = frozenset({"subreddits", "start_day", "end_day"})

_SUBREDDIT = re.compile(r"[A-Za-z0-9_]{2,21}")


def read_selection(selection: Mapping[str, Any]) -> list[tuple[date, str]]:
    """The (day, subreddit) streams a selection names, by day and then in the selection's order;
    ValueError says what is wrong. No stream may be named twice."""
    if "parts" in selection:
        parts = selection["parts"]
        if set(selection) != {"parts"}:
            raise ValueError("a selection with 'parts' names its subreddits and days only inside them")
        if (not isinstance(parts, list) or not parts
                or not all(isinstance(part, Mapping) for part in parts)):
            raise ValueError("selection 'parts' must list parts, each with 'subreddits', "
                             "'start_day' and 'end_day'")
    else:
        parts = [selection]
    streams: list[tuple[date, str]] = []
    named: set[tuple[date, str]] = set()
    for part in parts:
        subreddits, days = read_part(part)
        for day in days:
            for subreddit in subreddits:
                if (day, subreddit.lower()) in named:
                    raise ValueError(f"selection names r/{subreddit} on {day} twice")
                named.add((day, subreddit.lower()))
                streams.append((day, subreddit))
    return sorted(streams, key=lambda stream: stream[0])       # stable: same day keeps its order


def read_part(part: Mapping[str, Any]) -> tuple[list[str], list[date]]:
    """The subreddits and the UTC days one part names; ValueError says what is wrong.
    Any day is accepted: the time rule does not depend on how late the archive captured it."""
    unknown = sorted(set(part) - PART_KEYS)
    if unknown:
        raise ValueError(f"selection part has unknown keys {unknown}: a part names only "
                         "'subreddits', 'start_day' and 'end_day' (each Reddit Source reads one kind)")
    subreddits = part.get("subreddits")
    if (not isinstance(subreddits, list) or not subreddits
            or not all(isinstance(name, str) and _SUBREDDIT.fullmatch(name) for name in subreddits)
            or len({name.lower() for name in subreddits}) != len(subreddits)):
        raise ValueError("selection 'subreddits' must list distinct subreddit names without r/, "
                         "e.g. ['worldnews']")
    try:
        start, end = date.fromisoformat(part["start_day"]), date.fromisoformat(part["end_day"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("selection needs 'start_day' and 'end_day', UTC days such as '2026-08-15'") from None
    if end < start:
        raise ValueError("selection 'end_day' is before 'start_day'")
    return subreddits, [start + timedelta(days=n) for n in range((end - start).days + 1)]


def one_window(streams: list[tuple[date, str]]) -> bool:
    """Whether every selected subreddit covers the same contiguous days: only then does the end
    of a day mean every stream is complete up to it, so only then does a run state a
    complete-coverage frontier."""
    days = sorted({day for day, _ in streams})
    covered: dict[str, set[date]] = {}
    for day, subreddit in streams:
        covered.setdefault(subreddit.lower(), set()).add(day)
    return ((days[-1] - days[0]).days + 1 == len(days)
            and all(chosen == set(days) for chosen in covered.values()))
