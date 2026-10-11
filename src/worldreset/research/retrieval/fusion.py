"""Combine ranked lists by rank alone: reciprocal rank fusion, and Hybrid Retrievers built on it.

A Record's fused score is the sum of ``1 / (k + rank)`` over the lists it appears in. Ranks
need no comparable scores (BM25 and cosine similarity live on different scales), and the
result depends only on the input lists, so fusion keeps every guarantee its inputs have.

Each Retriever returns at most its depth, but ``fuse`` gives exactly the first part
of what fusing their full orders would give. A Record one Retriever returned and another ranks
below its depth gets that other place from the Retriever's full order (``Ranked.places``:
exact BM25 knows where every match stands); and the fused list stops where a Record outside
every returned list could come next. So ``news-hybrid`` (BM25's best 1,000 with the dense best
1,000) keeps every Record of either list, in the order the uncut fusion gave them.
"""

from __future__ import annotations

import functools
from collections.abc import Sequence
from typing import Any

import numpy as np

from worldreset.research.retrieval.base import (
    Candidate,
    Key,
    Ranked,
    Retriever,
    Scope,
    answer,
    merge_coverage,
)

RRF_K = 60      # the usual constant: damps the head of each list without ignoring its tail


def reciprocal_rank_fusion(lists: Sequence[list[Candidate]], k: int = RRF_K) -> list[Candidate]:
    """One list, best first, ties broken by Record id. A Record keeps the first anchor any list
    gives it."""
    fused: dict[tuple[tuple[str, str, str], int], list[Any]] = {}
    for ranked in lists:
        for rank, candidate in enumerate(ranked, 1):
            key = (candidate.index.identity, candidate.ordinal)        # one Record: segment, ordinal
            entry = fused.setdefault(key, [candidate.index, candidate.ordinal, 0.0, None])
            entry[2] += 1.0 / (k + rank)
            if entry[3] is None:
                entry[3] = candidate.anchor
    merged = [Candidate(index, ordinal, score, anchor) for index, ordinal, score, anchor in fused.values()]
    merged.sort(key=lambda candidate: (-candidate.score, candidate.record_id))
    return merged


def beyond(answers: Sequence[Ranked], fused: Sequence[Candidate]) -> list[Candidate]:
    """What the answers returned (or kept beyond their own fusion) that ``fused`` does not hold,
    each Record once, in answer and rank order (``Ranked.beyond``)."""
    seen = {(candidate.index.identity, candidate.ordinal) for candidate in fused}
    out = []
    for found in answers:
        for candidate in [*found.candidates, *found.beyond]:
            if (key := (candidate.index.identity, candidate.ordinal)) not in seen:
                seen.add(key)
                out.append(candidate)
    return out


def fuse(answers: Sequence[Ranked], k: int = RRF_K, *, disjoint: bool = False) -> list[Candidate]:
    """Reciprocal rank fusion of several answers: the Records they returned, each scored by its
    place in every answer's full order, kept only while no Record outside them could score as
    high. Best first, ties broken by Record id; a Record keeps the first anchor any answer gives.

    A Record's place in an answer is its rank among the answer's Candidates; below the answer's
    depth, ``places`` says it (0 where the answer does not match it). Places are added in the
    order of ``answers``, as ``reciprocal_rank_fusion`` adds them, so scores are the same floats.
    A Record in no list stands below the depth ``d`` of every answer that matched more than it
    returned, so it scores at most ``1 / (k + d + 1)`` from each of them (from one of them when
    the answers rank ``disjoint`` sets of Records, as different Sources' Retrievers do); only
    Records scoring above that are kept. So the result is the head of fusing the full orders
    whenever every such answer has ``places`` or the answers are disjoint. Without ``places``
    for such an answer, a Record below its depth gets nothing from it, as in fusing the returned
    lists alone, and the head is not exact. The anchor is the first a returned list gives, which
    is the uncut fusion's unless an answer listed earlier carries anchors below its depth.
    """
    entries: dict[Key, list[Any]] = {}
    for found in answers:
        for candidate in found.candidates:
            entry = entries.setdefault((candidate.index.identity, candidate.ordinal),
                                       [candidate.index, candidate.ordinal, None])
            if entry[2] is None:
                entry[2] = candidate.anchor
    keys = list(entries)
    places = []
    for found in answers:
        place = {(c.index.identity, c.ordinal): rank for rank, c in enumerate(found.candidates, 1)}
        below = [key for key in keys if key not in place]
        if below and found.cut and found.places is not None and not disjoint:
            place |= dict(zip(below, found.places(below), strict=True))
        places.append(place)
    fused = []
    for key in keys:
        score = 0.0
        for place in places:
            if place.get(key):
                score += 1.0 / (k + place[key])
        index, ordinal, anchor = entries[key]
        fused.append(Candidate(index, ordinal, score, anchor))
    outside = [1.0 / (k + len(found.candidates) + 1) for found in answers if found.cut]
    if outside:
        bound = max(outside) if disjoint else sum(outside)
        fused = [candidate for candidate in fused if candidate.score > bound]
    fused.sort(key=lambda candidate: (-candidate.score, candidate.record_id))
    return fused


class Hybrid:
    """Several Retrievers over the same Scopes, fused by rank, e.g. exact BM25 plus a dense
    vector Retriever for long text. Register it under its own name and let a Source name it."""

    def __init__(self, name: str, parts: Sequence[Retriever], k: int = RRF_K) -> None:
        if len(parts) < 2:
            raise ValueError("a Hybrid Retriever fuses at least two Retrievers")
        self.name, self.parts, self.k = name, tuple(parts), k

    def prepare(self, manifest: Any) -> dict[str, Any]:
        return {part.name: report for part in self.parts if (report := part.prepare(manifest))}

    def rank(self, query: str, scopes: Sequence[Scope]) -> list[Candidate]:
        return self.search(query, scopes).candidates

    def search(self, query: str, scopes: Sequence[Scope]) -> Ranked:
        """The parts' answers fused by rank (``fuse``); a Record is matched when any part
        matches it."""
        answers = [answer(part, query, scopes) for part in self.parts]
        matched = [functools.reduce(np.union1d, ordinals) for ordinals in zip(*(a.matched for a in answers),
                                                                               strict=True)]
        fused = fuse(answers, self.k)
        return Ranked(fused, matched, beyond=beyond(answers, fused))

    def coverage(self, scopes: Sequence[Scope]) -> dict[str, Any]:
        """The coverage statements of the parts that make one (see ``base.py``)."""
        statements: dict[str, Any] = {}
        for part in self.parts:
            if (report := getattr(part, "coverage", None)) is not None:
                merge_coverage(statements, report(scopes))
        return statements
