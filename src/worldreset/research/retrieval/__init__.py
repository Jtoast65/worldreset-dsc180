"""Retrievers rank the eligible Records of a search; each Source names the one that serves it.

- ``base.py``: the contract (Scope, Candidate, Retriever) and the guarantees every Retriever keeps.
- ``bm25.py``: exact visible-set BM25, the default of every Source that names no other (news names ``news-hybrid``).
- ``dense.py``: dense vectors, a Record scored by its best chunk, over
  ``vector_segments.py``, one Lance dataset of chunk vectors per month segment.
- ``fusion.py``: reciprocal rank fusion, and Hybrid, a Retriever made of several.
- ``settings.py``: ``RetrievalSettings``, the trusted configuration every Retriever is built
  with, read once at the process edge.

A Source picks its Retriever with ``retriever="..."`` in its SPEC (default ``exact-bm25``).
Sources that name the same Retriever are ranked by it together, so BM25 statistics stay shared
across them. When one search spans Sources with different Retrievers, each Retriever ranks its
own Sources and the lists are merged by reciprocal rank fusion; every Record is in one list.

For experiments, trusted configuration can serve a Source with another registered Retriever
without touching its SPEC: ``RetrievalSettings(retrievers={"forecast-news": "news-hybrid"})``,
which a process reads once from ``WORLDRESET_RETRIEVERS='{"forecast-news": "news-hybrid"}'``
or, in a script that takes it as flags, from ``--retriever forecast-news=news-hybrid``. No Tool
argument can choose a Retriever; the Receipt records the overrides in effect.

To add a Retriever: implement the contract in a module here, add its factory, taking the store
and the ``RetrievalSettings``, to ``RETRIEVERS``, and name it in the SPEC of the Sources it
should serve. A Hybrid is registered the same way, as ``news-hybrid`` is below. A variant can
be tried before it has a name here: ``Retrieval``, ``ResearchService`` and the evaluation
harness take a registry of their own.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

import numpy as np

from worldreset.adapters.registry import specs
from worldreset.research import base_index
from worldreset.research.retrieval.base import (
    Candidate,
    Ranked,
    Retriever,
    Scope,
    answer,
    merge_coverage,
)
from worldreset.research.retrieval.bm25 import ExactBM25
from worldreset.research.retrieval.dense import DenseVectors
from worldreset.research.retrieval.fusion import Hybrid, beyond, fuse, reciprocal_rank_fusion
from worldreset.research.retrieval.settings import DenseSettings, RetrievalSettings

__all__ = ["RETRIEVERS", "Candidate", "DenseSettings", "DenseVectors", "ExactBM25", "Hybrid", "Ranked", "Retrieval",
           "RetrievalSettings", "Retriever", "RetrieverFactory", "Scope", "prepare_environment",
           "reciprocal_rank_fusion"]

# A factory builds a Retriever for a RecordStore (a Retriever with its own index files finds
# them there) and the process's RetrievalSettings (its Embedder and knobs).
RetrieverFactory = Callable[[Any, RetrievalSettings], Retriever]

# Name -> factory.
RETRIEVERS: dict[str, RetrieverFactory] = {
    ExactBM25.name: lambda store, settings: ExactBM25(store),
    # Qwen3-Embedding-8B vectors truncated to 1,024 dimensions (the dimension is in the name
    # and in every vector segment's fingerprint).
    "dense-qwen3-8b-1024": lambda store, settings: DenseVectors(store, settings, name="dense-qwen3-8b-1024",
                                                                dimension=1024),
    # BM25 and dense vectors fused by rank: the candidate default for news.
    "news-hybrid": lambda store, settings: Hybrid("news-hybrid", [
        ExactBM25(store), DenseVectors(store, settings, name="dense-qwen3-8b-1024", dimension=1024)]),
}


class Retrieval:
    """The Retrievers one service or publication run uses, each built once for its store and
    ``settings``, from the factories in ``registry`` (by default ``RETRIEVERS``).

    ``settings.retrievers`` (Source id -> Retriever name) replace what Sources' SPECs name;
    like the rest of the settings it is trusted configuration, fixed for the life of this object.
    """

    def __init__(self, store: Any, settings: RetrievalSettings,
                 registry: Mapping[str, RetrieverFactory] | None = None) -> None:
        self.store = store
        self.settings = settings
        self.registry = RETRIEVERS if registry is None else registry
        for source_id, name in settings.retrievers.items():
            if source_id not in specs():
                raise ValueError(f"a Retriever override names unknown Source {source_id!r}")
            if name not in self.registry:
                raise ValueError(f"a Retriever override names unknown Retriever {name!r}; "
                                 f"registered: {', '.join(self.registry)}")
        self._built: dict[str, Retriever] = {}

    def get(self, name: str) -> Retriever:
        if name not in self._built:
            if name not in self.registry:
                raise KeyError(f"unknown Retriever {name!r}; registered: {', '.join(self.registry)}")
            self._built[name] = self.registry[name](self.store, self.settings)
        return self._built[name]

    def retriever_of(self, source_id: str) -> str:
        return self.settings.retrievers.get(source_id) or specs()[source_id].retriever

    def _groups(self, scopes: Sequence[Scope], sources: Sequence[str] | None) -> dict[str, list[Scope]]:
        groups: dict[str, list[Scope]] = {self.retriever_of(source): [] for source in sources or ()}
        for scope in scopes:
            groups.setdefault(self.retriever_of(scope.source_id), []).append(scope)
        return groups

    def rank(self, query: str, scopes: Sequence[Scope],
             sources: Sequence[str] | None = None) -> tuple[list[Candidate], str]:
        """The Candidates of one search, best first, and the name of what ranked them."""
        ranked, name = self.search(query, scopes, sources)
        return ranked.candidates, name

    def search(self, query: str, scopes: Sequence[Scope],
               sources: Sequence[str] | None = None) -> tuple[Ranked, str]:
        """One search's Candidates and matches (``matched`` in the order of ``scopes``), and the
        name of what ranked them for the Receipt.

        ``sources`` lists every Source the search covers, the Scopes' by default. A Source with
        no visible segment has no Scope but still names its Retriever, so the Receipt does not
        depend on whether its first Record is visible yet. Each Scope belongs to one
        Retriever's group, so the groups' matches never overlap.
        """
        groups = self._groups(scopes, sources)
        answers, matched = [], {}
        for name in sorted(groups):
            found = answer(self.get(name), query, groups[name])
            _require_eligible(name, found, groups[name])
            answers.append(found)
            matched |= {scope.index.identity: ordinals for scope, ordinals in zip(groups[name], found.matched,
                                                                                  strict=True)}
        in_order = [matched[scope.index.identity] for scope in scopes]
        if len(answers) == 1:
            return Ranked(answers[0].candidates, in_order, beyond=answers[0].beyond), next(iter(groups))
        fused = fuse(answers, disjoint=True)
        return (Ranked(fused, in_order, beyond=beyond(answers, fused)),
                "rrf(" + ",".join(sorted(groups)) + ")")

    def coverage(self, scopes: Sequence[Scope], sources: Sequence[str] | None = None) -> dict[str, Any]:
        """The coverage statements of the Retrievers that rank these Scopes, for the Receipt;
        empty when none makes one (exact BM25 ranks every eligible Record)."""
        statements: dict[str, Any] = {}
        for name, group in sorted(self._groups(scopes, sources).items()):
            if (report := getattr(self.get(name), "coverage", None)) is not None:
                merge_coverage(statements, report(group))
        return statements

    def prepare(self, manifest: Any) -> dict[str, Any]:
        """Build every index the manifest's Source versions need: the base index of each
        segment (visibility, filters, BM25 postings) and each version's groups, then each
        Retriever's own, for the Sources that Retriever serves."""
        report = base_index.persist_environment(self.store, manifest)
        served: dict[str, list[str]] = {}
        for source_id in sorted(manifest.sources):
            if source_id in specs():
                served.setdefault(self.retriever_of(source_id), []).append(source_id)
        extra = {}
        for name, sources in sorted(served.items()):
            part = replace(manifest, sources={source: manifest.sources[source] for source in sources})
            if done := self.get(name).prepare(part):
                extra[name] = done
        return report | ({"retrievers": extra} if extra else {})


def _require_eligible(name: str, found: Ranked, scopes: Sequence[Scope]) -> None:
    """The seam's own check: a Candidate or match outside its Scope's eligible set would reveal a
    Record the agent may not see (a match through the total and the time order), so it fails
    the request instead of being dropped quietly."""
    for scope, ordinals in zip(scopes, found.matched, strict=True):
        if not np.isin(ordinals, scope.eligible).all():
            raise RuntimeError(f"Retriever {name!r} matched a Record of segment {scope.index.month} "
                               "that is not eligible in this search")
    eligible = {scope.index.identity: scope.eligible for scope in scopes}
    returned: dict[tuple[str, str, str], list[Candidate]] = {}
    for candidate in found.candidates:
        returned.setdefault(candidate.index.identity, []).append(candidate)
    for key, candidates in returned.items():
        ordinals = np.fromiter((c.ordinal for c in candidates), np.int64, len(candidates))
        allowed = eligible.get(key, np.empty(0, np.int64))
        outside = ~np.isin(ordinals, allowed)
        if outside.any():
            leaked = candidates[int(np.argmax(outside))]
            label = (repr(leaked.record_id) if 0 <= leaked.ordinal < len(leaked.index.record_ids)
                     else f"ordinal {leaked.ordinal} of segment {leaked.index.month}")
            raise RuntimeError(f"Retriever {name!r} returned {label}, which is not eligible in this search")


def prepare_environment(store: Any, manifest: Any, settings: RetrievalSettings | None = None) -> dict[str, Any]:
    """What publication scripts pass to ``publish`` as ``prepare``: all indexes, built or reused.

    ``settings`` are those the service will run with, so publication builds what searches will
    read. When None, the environment is read now, as the service reads it when it starts.
    """
    return Retrieval(store, RetrievalSettings.from_environment() if settings is None else settings
                     ).prepare(manifest)
