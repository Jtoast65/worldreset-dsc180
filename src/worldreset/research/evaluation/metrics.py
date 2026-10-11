"""Ranking metrics over one search's Record ids (best first, each once) and a query's grades.

- **nDCG@k** (k = 10): discounted cumulative gain of the first k results, divided by that of
  the ideal ordering of every relevant Record. The gain of a Record is its grade (linear
  gain, as ``trec_eval``'s ``ndcg_cut``), discounted by ``log2(rank + 1)``; unjudged and
  non-relevant Records gain 0. 1.0 means the k best-graded Records come first, in grade order.
- **recall@k** (k = 50 for the gate; k = 10 to compare two dense Retrievers): the share of
  relevant Records (any grade from 1 up) among the first k.
- **judged@k** (k = 10): the share of the first k results that were judged at all. It is no
  quality measure: a low value warns that the metrics treat many unseen Records as non-relevant.

Averages are plain means over queries (each query counts once).
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence

NDCG_AT, RECALL_AT, JUDGED_AT = 10, 50, 10


def dcg(gains: Sequence[float]) -> float:
    """Sum of ``gain / log2(rank + 1)`` with ranks from 1."""
    return sum(gain / math.log2(rank + 1) for rank, gain in enumerate(gains, 1))


def ndcg_at(ranked: Sequence[str], relevant: Mapping[str, int], k: int = NDCG_AT) -> float:
    ideal = dcg(sorted(relevant.values(), reverse=True)[:k])
    if ideal <= 0:
        raise ValueError("nDCG needs at least one relevant Record")
    return dcg([relevant.get(record_id, 0) for record_id in ranked[:k]]) / ideal


def recall_at(ranked: Sequence[str], relevant: Mapping[str, int], k: int = RECALL_AT) -> float:
    wanted = {record_id for record_id, grade in relevant.items() if grade > 0}
    if not wanted:
        raise ValueError("recall needs at least one relevant Record")
    return len(wanted.intersection(ranked[:k])) / len(wanted)


def judged_at(ranked: Sequence[str], judged: Collection[str], k: int = JUDGED_AT) -> float | None:
    """None when the search returned nothing."""
    top = ranked[:k]
    return sum(record_id in judged for record_id in top) / len(top) if top else None


def mean(values: Sequence[float | None]) -> float | None:
    """The mean of the values that are not None; None when there are none."""
    present = [value for value in values if value is not None]
    return sum(present) / len(present) if present else None


def percentile(values: Sequence[float], q: float) -> float:
    """The q-th percentile (0-100) with linear interpolation between closest ranks, as numpy's
    default: the 95th of 20 values lies between the 19th and the 20th."""
    if not values:
        raise ValueError("a percentile needs at least one value")
    ordered = sorted(values)
    position = (len(ordered) - 1) * q / 100
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)
