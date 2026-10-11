"""The Retriever contract: rank the eligible Records of some month segments for one query.

A Retriever never decides what is visible. The research service first computes each
Scope's ``eligible`` ordinals (visible at the As-of time, then every filter and the
latest-version rule), and a Retriever ranks only inside them. Every Retriever must be:

- **eligible-only**: each Candidate is one of its Scope's eligible ordinals. The service
  checks this for every Candidate and fails the request otherwise.
- **future-invariant**: Records whose Available-at is after the As-of time change no
  Candidate, score or order. Their ordinals are outside every Scope, and nothing a Retriever
  precomputes may depend on them either: corpus statistics come from the eligible sets, and
  an approximate (ANN) index may only be used for a closed segment (``Scope.closed``); the
  segment holding the As-of time is searched exactly, even when every Record it holds so
  far is visible, because a later publication may add Records to it.
- **deterministic**: the same query and Scopes give the same list. A cursor page reuses its
  search's answer while the service keeps it and ranks again otherwise, which must give the
  same pages.

``tests/research/test_retrieval.py`` checks these for every registered Retriever.

A Retriever returns at most its depth of Candidates, best first (exact BM25 1,000, a dense
Retriever 1,000), so the work after ranking is bounded by depths, not by the eligible
set. It may also say which Records it *matches* (``search`` returning ``Ranked``): exact BM25
matches every eligible Record holding a query word, many more than it returns. A search's
``total`` counts the matches, a time-ordered search pages through all of them, and a
relevance-ordered one through the Candidates. Matches beyond the Candidates must be a function
of the eligible Records and the query alone, as word matches are, because the view identity
covers them only through the visible Records. A Retriever without ``search`` matches exactly
what ``rank`` returns.

A Retriever may also define ``coverage(scopes) -> {retriever name: statement}``: what the
Receipt should say about how much of the eligible set it could rank (a dense Retriever ranks
only Records that have vectors). The service records it next to the Retriever's name.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np

from worldreset.research.lexical_index import SegmentIndex
from worldreset.storage.record_store import Segment


@dataclass(frozen=True)
class Scope:
    """One month segment's part of a search.

    A search has one Scope per segment that holds a visible Record of a searched Source, in
    month order. Ordinals are local to the segment: ordinal ``i`` is row ``i`` of its Lance
    dataset (``RecordStore.segment_records_at`` reads it). Every Record of the segment is
    visible exactly when ``n_visible == segment.record_count``; only the segment holding the
    As-of time can be cut. A Retriever keys its own per-segment data by ``segment.identity``.

    ``closed`` says the segment's month ended before the As-of time's month began. Such a
    segment is entirely visible, and no Record after the As-of time can ever be in it, so an
    approximate index over it cannot be changed by one. The As-of month's segment is never
    closed, even when every Record published so far is visible: a later publication may add
    Records after the As-of time to that month, and then it must be searched the same way.
    """

    segment: Segment        # identity (Source, month, content digest), dataset, record count
    index: SegmentIndex     # the segment's base index: Record ids, times, filter columns, postings
    eligible: np.ndarray    # sorted local ordinals visible at the As-of time that pass every filter
    n_visible: int          # the visible prefix: ordinals are sorted by (available_at, record_id)
    closed: bool = False    # the month ended before the As-of month (see above)

    @property
    def source_id(self) -> str:
        return self.segment.source_id


@dataclass(frozen=True)
class Candidate:
    """One ranked Record, ``ordinal`` in ``index``'s segment. ``anchor`` is the character
    offset of the match in the Record's projection text when the Retriever knows it, so a
    match that shares no query word still gets a snippet and a ``#L`` ref."""

    index: SegmentIndex
    ordinal: int
    score: float
    anchor: int | None = None

    @property
    def record_id(self) -> str:
        return self.index.record_ids[self.ordinal]


Key = tuple[tuple[str, str, str], int]     # one Record: its segment's identity and local ordinal


@dataclass(frozen=True)
class Ranked:
    """A Retriever's answer for one search: ``candidates``, at most its depth, best first, and
    ``matched``, for each Scope in the order given, the sorted eligible ordinals it matches,
    every Candidate's among them. A Retriever that matches more than it returns may also say
    where any Record stands in its full order (``places``: 1-based, 0 for no match), so a
    fusion can score a Record another Retriever found below this one's depth exactly.

    ``beyond`` holds what a fusion's parts returned but the fused list could not keep (it
    stops where a Record outside every list could come next): those Records still count among
    the matches and may depend on more than the visible Records (a dense part's vectors), so the
    view identity covers them too."""

    candidates: list[Candidate]
    matched: list[np.ndarray]
    places: Callable[[list[Key]], list[int]] | None = None
    beyond: list[Candidate] = field(default_factory=list)

    @property
    def cut(self) -> bool:
        """Whether it matched Records it did not return."""
        return sum(len(ordinals) for ordinals in self.matched) > len(self.candidates)


def answer(retriever: Any, query: str, scopes: Sequence[Scope]) -> Ranked:
    """What a Retriever returns for a search: its ``search`` when it defines one, else its
    ``rank`` list, which is then everything it matches."""
    if (search := getattr(retriever, "search", None)) is not None:
        return search(query, scopes)
    candidates = retriever.rank(query, scopes)
    return Ranked(candidates, matched_by(candidates, scopes))


def matched_by(candidates: Sequence[Candidate], scopes: Sequence[Scope]) -> list[np.ndarray]:
    """For each Scope, the sorted ordinals of the Candidates in its segment."""
    by_segment: dict[tuple[str, str, str], list[int]] = {}
    for candidate in candidates:
        by_segment.setdefault(candidate.index.identity, []).append(candidate.ordinal)
    return [np.unique(np.array(by_segment.get(scope.index.identity, []), np.int64)) for scope in scopes]


def merge_coverage(statements: dict[str, Any], statement: dict[str, Any]) -> dict[str, Any]:
    """Add one ``coverage`` result to others: the same Retriever may rank several groups of
    Sources (alone for one Source, inside a Hybrid for another), so its ``sources`` merge."""
    for name, entry in statement.items():
        if name in statements and "sources" in entry:
            entry = {**statements[name], **entry, "sources": {**statements[name].get("sources", {}),
                                                              **entry["sources"]}}
        statements[name] = entry
    return statements


class Retriever(Protocol):
    name: str

    def prepare(self, manifest: Any) -> dict[str, Any]:
        """Build whatever derived index this Retriever needs for the manifest's Source
        versions, one per segment keyed by ``segment.identity`` and reused when present.
        Publication calls it before the head moves; the API only reads. Returns a small JSON-able
        report."""
        ...

    def rank(self, query: str, scopes: Sequence[Scope]) -> list[Candidate]:
        """Candidates with positive relevance, best first, at most the Retriever's depth; ties
        broken by Record id. (Optionally also ``search(query, scopes) -> Ranked``, the same
        Candidates and every Record matched; see the module docstring.)"""
        ...
