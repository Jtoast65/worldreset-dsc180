"""Exact visible-set BM25: the default Retriever of every Source."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from worldreset.research import lexical_index as lx
from worldreset.research.retrieval.base import Candidate, Ranked, Scope

# Records per search: the best TOP_K matches, as a dense Retriever returns its best 1,000.
# Reciprocal rank fusion conventionally fuses lists of this depth.
TOP_K = 1_000


class ExactBM25:
    """BM25 whose statistics (N, average length, document frequencies) come from the union of
    the Scopes' eligible sets, so its scores equal a full scan of exactly those Records and
    Sources ranked together share one scale. Postings live in each segment's base index,
    which publication always builds, so there is nothing extra to prepare.

    It returns the first ``top_k`` matches of the full order (descending score, then Record
    id), and says which Records it matches: every eligible Record holding a query word. A
    search's ``total`` counts the matches and a time-ordered search lists all of them; a
    relevance-ordered cursor pages through the first ``top_k``. Scores are computed for every
    eligible Record in numpy; only the returned ones become Candidates.
    """

    name = "exact-bm25"

    def __init__(self, store: Any = None, *, top_k: int | None = None) -> None:
        self.store = store
        self.top_k = TOP_K if top_k is None else top_k

    def prepare(self, manifest: Any) -> dict[str, Any]:
        return {}

    def rank(self, query: str, scopes: Sequence[Scope]) -> list[Candidate]:
        return self.search(query, scopes).candidates

    def search(self, query: str, scopes: Sequence[Scope]) -> Ranked:
        terms = sorted(set(lx.tokens(query)))
        hits = [lx.collect(scope.index, scope.eligible, scope.n_visible, terms) for scope in scopes]
        ranked, matched, order = lx.search(hits, terms, self.top_k)
        position = {scope.index.identity: number for number, scope in enumerate(scopes)}
        return Ranked([Candidate(item.index, ordinal, score) for _record_id, score, item, ordinal in ranked], matched,
                      lambda keys: order.places([(position[identity], ordinal) for identity, ordinal in keys]))
