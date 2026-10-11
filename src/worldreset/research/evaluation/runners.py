"""The three runners: relevance, future-only invariance and latency.

Each runs real searches through ``ResearchService``, so what is measured is what an agent's
``search`` Tool returns: the time gate, filters, the Retriever seam, fusion and the rendered
view. A Retriever configuration is a name in a Retriever registry (``RETRIEVERS`` unless the
caller passes its own, so a variant can be evaluated before it is registered), served to the
qrels' Sources through a Retriever override on top of the run's ``RetrievalSettings``, which
also give a dense Retriever its query Embedder, as in the service. Every search runs against
one pinned Environment version (``PinnedStore``), never whatever the Published head happens to
be, and the head is never moved.

Each runner builds a fresh service per Retriever (``services``): a dense Retriever keeps every
query vector it embeds for the life of its service, so a service that has seen a query answers
it again without calling the embedding server, and a latency taken there would be too low.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from worldreset.research import lexical_index as lx
from worldreset.research.base_index import BaseIndexes
from worldreset.research.evaluation import metrics
from worldreset.research.evaluation.qrels import JudgedQuery, Query
from worldreset.research.models import DateContext, SearchRequest
from worldreset.research.retrieval import RetrievalSettings, RetrieverFactory
from worldreset.research.service import ResearchError, ResearchService
from worldreset.storage.record_store import EnvironmentManifest, RecordStore

PAGE = 50                         # recall@50 needs the first 50 results: one page at the maximum
WARM_UP = "warm up the indexes"   # an untimed query that loads indexes and vectors before timing

# (Environment version, Retriever name) -> a fresh ResearchService ranking with that Retriever.
ServiceFactory = Callable[[str, str], ResearchService]


class EvaluationError(RuntimeError):
    """The evaluation cannot run as asked (a failing search, qrels that do not fit the store)."""


class PinnedStore(RecordStore):
    """A RecordStore whose default Environment version is a fixed one instead of the Published
    head, so a ResearchService built on it searches that version. Nothing is written; the
    invariance runner sets ``environment_version`` to search a second version."""

    def __init__(self, root: Path, environment_version: str) -> None:
        super().__init__(root)
        self.environment_version = environment_version

    def resolve(self, environment_version: str | None = None) -> EnvironmentManifest:
        return super().resolve(environment_version or self.environment_version)


def services(root: Path, sources: Sequence[str], settings: RetrievalSettings,
             registry: Mapping[str, RetrieverFactory] | None = None) -> ServiceFactory:
    """Fresh services over the store at ``root`` that serve ``sources`` with the named Retriever
    of ``registry`` (default ``RETRIEVERS``), on top of ``settings``."""
    def make(environment: str, retriever: str) -> ResearchService:
        return ResearchService(PinnedStore(root, environment), settings=settings.serving(sources, retriever),
                               registry=registry)
    return make


def search(service: ResearchService, query: Query, *, limit: int | None = PAGE,
           text: str | None = None) -> dict[str, Any]:
    """One ``search`` call as an agent makes it: the query (or ``text``) at its As-of time,
    in its Source; ``limit=None`` is the default page an agent gets."""
    request = SearchRequest(context=DateContext(as_of=query.as_of), query=text or query.query,
                            source=query.source, limit=limit)
    try:
        return service.search(request)
    except ResearchError as error:
        raise EvaluationError(f"{query.id}: the search failed: {error.detail}") from error


def ranked_ids(response: dict[str, Any]) -> list[str]:
    """Record ids of a search page, best first."""
    if "results" in response:
        return [item["id"] for item in response["results"]]
    return list(response.get("record_ids", []))          # a table Source's page


# --- relevance ------------------------------------------------------------------------------

def run_relevance(make_service: ServiceFactory, environment: str, queries: Sequence[JudgedQuery],
                  retrievers: Sequence[str]) -> dict[str, dict[str, Any]]:
    """nDCG@10 and recall@50 (the gate's measures), recall@10 (for comparing two dense
    Retrievers, such as two vector dimensions) and judged@10 of each Retriever, per query and
    averaged. ``ranked_by`` lists what the Receipts say ranked the searches."""
    out = {}
    for name in retrievers:
        service = make_service(environment, name)
        rows, ranked_by = [], set()
        for query in queries:
            response = search(service, query)
            ranked = ranked_ids(response)
            ranked_by.add(response["receipt"]["retriever"])
            rows.append({"id": query.id, "ndcg@10": metrics.ndcg_at(ranked, query.relevant),
                         "recall@50": metrics.recall_at(ranked, query.relevant),
                         "recall@10": metrics.recall_at(ranked, query.relevant, 10),
                         "judged@10": metrics.judged_at(ranked, query.judged),
                         "returned": len(ranked), "total": response["total"]})
        out[name] = {"ranked_by": sorted(ranked_by),
                     **{key: metrics.mean([row[key] for row in rows])
                        for key in ("ndcg@10", "recall@50", "recall@10", "judged@10")},
                     "queries": rows}
    return out


# --- future-only invariance -------------------------------------------------------------------

def differences(first: dict[str, Any], second: dict[str, Any]) -> list[str]:
    """What differs between two responses to the same search: everything the agent sees (the
    page, its total, the rendered view with the random cursor token masked) and the Receipt
    fields that must not depend on later Records. The Environment id and the segment list
    differ by design."""
    fields = [key for key in ("total", "scope", "results", "columns", "rows", "record_ids", "constants")
              if first.get(key) != second.get(key)]
    if _view(first) != _view(second):
        fields.append("view")
    fields += [f"receipt.{key}" for key in ("visible_view_id", "retriever", "coverage")
               if first["receipt"].get(key) != second["receipt"].get(key)]
    return fields


def _view(response: dict[str, Any]) -> str:
    cursor = response.get("cursor")
    return response["view"].replace(cursor, "<cursor>") if cursor else response["view"]


def compare_corpora(store: RecordStore, environment: str, other: str,
                    queries: Sequence[Query]) -> tuple[list[dict[str, Any]], list[str]]:
    """Whether two Environment versions can show future-only invariance for these queries.

    For each Source and As-of time of the queries: the Records visible in each (they must be
    the same, or a difference in results is not about the future) and the Records after the
    As-of time (they must differ in at least one Source, or there is nothing to be invariant
    to). Returns one row per Source and As-of time, and the problems found.
    """
    indexes = BaseIndexes(store)
    manifests = {label: store.resolve(version) for label, version in (("environment", environment),
                                                                       ("other", other))}
    rows, problems = [], []
    for as_of, source in sorted({(query.as_of, query.source or "") for query in queries}):
        as_of_us = lx.micros(as_of)
        names = [source] if source else sorted({name for m in manifests.values() for name in m.sources})
        later_differs = False
        for name in names:
            seen = {}
            for label, manifest in manifests.items():
                ref = manifest.sources.get(name)
                if ref is None:
                    seen[label] = {"visible": 0, "later": 0, "digest": "", "segments": ()}
                    continue
                prefix = indexes.visible(ref, as_of_us)
                segments = store.source_version(ref).segments
                seen[label] = {"visible": prefix.count, "digest": prefix.digest(),
                               "later": sum(segment.record_count for segment in segments) - prefix.count,
                               "segments": tuple(segment.identity for segment in segments)}
            if seen["environment"]["digest"] != seen["other"]["digest"]:
                problems.append(f"{name} differs at or before {as_of.isoformat()} between {environment} and "
                                f"{other} ({seen['environment']['visible']} against {seen['other']['visible']} "
                                "visible Records): their results may differ for reasons other than the future")
            later_differs |= seen["environment"]["segments"] != seen["other"]["segments"]
            rows.append({"source": name, "as_of": as_of.isoformat(), "visible": seen["environment"]["visible"],
                         "later": {environment: seen["environment"]["later"], other: seen["other"]["later"]}})
        if not later_differs:
            problems.append(f"{environment} and {other} hold the same Records of "
                            f"{source or 'every Source'}: nothing after {as_of.isoformat()} to be invariant to")
    return rows, problems


def run_invariance(make_service: ServiceFactory, store: RecordStore, environment: str, other: str,
                   queries: Sequence[Query], retrievers: Sequence[str]) -> dict[str, Any]:
    """Search every query in both Environment versions with each Retriever; the responses
    must be identical. ``other`` holds the same Records up to each As-of time and different
    ones after it (typically: the version before a later day was merged, or after).

    One service searches both versions, switching the version its ``PinnedStore`` resolves,
    so the two searches share everything but the corpus, in particular the query vector a
    dense Retriever embedded once: an embedding server whose answers vary slightly cannot
    pass for a leak. Every cache a service keeps is keyed by segment content, so nothing
    one version loaded can stand in for the other's.
    """
    corpora, problems = compare_corpora(store, environment, other, queries)
    result: dict[str, Any] = {"environment": environment, "other": other, "corpora": corpora,
                              "problems": problems, "retrievers": {}}
    if problems:
        return result
    for name in retrievers:
        service = make_service(environment, name)
        if not isinstance(service.store, PinnedStore):
            raise TypeError("the invariance runner needs services over a PinnedStore (see services())")
        differing = []
        for query in queries:
            responses = []
            for version in (environment, other):
                service.store.environment_version = version
                responses.append(search(service, query))
            service.store.environment_version = environment
            if fields := differences(*responses):
                differing.append({"id": query.id, "fields": fields})
        result["retrievers"][name] = {"queries": len(queries), "identical": len(queries) - len(differing),
                                      "differences": differing}
    return result


# --- latency ----------------------------------------------------------------------------------

def run_latency(make_service: ServiceFactory, environment: str, queries: Sequence[Query],
                retrievers: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Wall time of one ``search`` (the default page) per distinct query, per Retriever.

    Each Retriever gets a fresh service, warmed by one untimed query per As-of time and Source
    so the timings do not include loading indexes and vector segments for the first time.
    Each timed query is new to the service, so a dense Retriever pays for embedding it, as it
    does for every new query an agent sends.
    """
    distinct = list({(query.query, query.as_of, query.source): query for query in queries}.values())
    texts = {query.query for query in distinct}
    warm_up = WARM_UP if WARM_UP not in texts else f"{WARM_UP} {len(texts)}"
    out = {}
    for name in retrievers:
        service = make_service(environment, name)
        for query in {(query.as_of, query.source): query for query in distinct}.values():
            search(service, replace(query, id=f"{query.id} (warm-up)"), limit=None, text=warm_up)
        samples = []
        for query in distinct:
            started = time.perf_counter()
            search(service, query, limit=None)
            samples.append((time.perf_counter() - started) * 1000)
        out[name] = {"queries": len(samples), "p50_ms": metrics.percentile(samples, 50),
                     "p95_ms": metrics.percentile(samples, 95), "max_ms": max(samples),
                     "samples_ms": [round(sample, 2) for sample in samples]}
    return out
