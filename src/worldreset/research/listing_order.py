"""The order of a search without a query, computed only as far as the page it shows.

A listing orders a search's eligible Records by when they became visible, newest first (the
default) or oldest first, Records visible at the same instant by Record id. It is the order
the research service once got by sorting every eligible Record; this module gets the same
order without the sort. Rows of a month segment, and so its local ordinals, are sorted by
``(available_at, record_id)``, so each Scope's eligible ordinals are already in
time order, and a listing is a merge of its Scopes. The merge reads each Scope only as far as
the requested page needs, one group of Records visible at the same instant at a time, so a
page costs about ``stop`` Records plus one group per Scope however many Records are eligible.
Finding each Scope's times is one numpy slice of its base index.

Table Sources listed in their native key order (period, vintage, open time ...) are not
in time order and are still sorted in full by the service.
"""

from __future__ import annotations

import heapq
from collections.abc import Iterator, Sequence
from itertools import islice
from operator import itemgetter

import numpy as np

from worldreset.research.retrieval.base import Scope


def page(scopes: Sequence[Scope], *, newest: bool, start: int, stop: int) -> list[tuple[Scope, int]]:
    """Positions ``start`` to ``stop`` (exclusive) of the listing of these Scopes' eligible
    Records, as ``(scope, local ordinal)``. Newest first orders by descending visible time,
    oldest first by ascending; both break ties by ascending Record id."""
    merged = heapq.merge(*(_in_time_order(scope, newest) for scope in scopes), key=itemgetter(0))
    return [(scope, ordinal) for _key, scope, ordinal in islice(merged, start, stop)]


def _in_time_order(scope: Scope, newest: bool) -> Iterator[tuple[tuple[int, str], Scope, int]]:
    """One Scope's eligible Records in listing order, each with its merge key: (visible time,
    negated for newest first, then Record id)."""
    eligible = scope.eligible
    if not len(eligible):
        return
    times = scope.index.available[eligible]        # ascending, as the ordinals are
    ids = scope.index.record_ids
    low, high = 0, len(eligible)
    while low < high:
        # The next group of Records visible at one instant, from the end for newest first.
        if newest:
            instant = times[high - 1]
            first, last = int(np.searchsorted(times, instant, side="left")), high
            high = first
        else:
            instant = times[low]
            first, last = low, int(np.searchsorted(times, instant, side="right"))
            low = last
        when = -int(instant) if newest else int(instant)
        for ordinal in sorted(eligible[first:last].tolist(), key=ids.__getitem__):
            yield (when, ids[ordinal]), scope, ordinal
