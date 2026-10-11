"""One evaluation in one call: check the qrels against the store, run the three runners, judge
the gates. The maintainers' evaluation command is a thin command line around ``evaluate``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.research.evaluation import gates as gating
from worldreset.research.evaluation import qrels as qrels_module
from worldreset.research.evaluation import runners
from worldreset.research.evaluation.qrels import JudgedQuery
from worldreset.research.retrieval import RETRIEVERS, RetrievalSettings, RetrieverFactory
from worldreset.storage.record_store import EnvironmentManifest, RecordStore

KIND = "worldreset-retrieval-evaluation"


def _resolve(store: RecordStore, version: str | None) -> EnvironmentManifest:
    """An Environment version (None: the Published head), or an error naming it."""
    try:
        return store.resolve(version)
    except (FileNotFoundError, KeyError, ValueError) as error:
        raise runners.EvaluationError(f"no Environment version {version or '(Published head)'} in "
                                      f"{store.root}: {error}") from error


def evaluate(root: Path, queries: Sequence[JudgedQuery], retrievers: Sequence[str], *,
             baseline: str = gating.BASELINE, environment: str | None = None, other: str | None = None,
             budget_ms: float | None = None, sources: Sequence[str] | None = None,
             settings: RetrievalSettings | None = None,
             registry: Mapping[str, RetrieverFactory] | None = None) -> dict[str, Any]:
    """Evaluate each Retriever (and the baseline) on the qrels against one Environment version.

    ``environment`` is the version evaluated (default: the Published head, resolved once and
    then pinned); ``other`` a second version for the invariance runner (skipped when None, and
    its gate then fails). ``sources`` are the Sources the Retrievers serve, by default every
    Source the qrels name. Each Retriever is served to them on top of ``settings`` (None: the
    environment, read once, now) and looked up in ``registry`` (default ``RETRIEVERS``; pass
    another to evaluate a variant without registering it). Returns a JSON-able result, which
    states the settings and any Retriever not built by its registered factory;
    ``report.render`` prints it.
    """
    settings = RetrievalSettings.from_environment() if settings is None else settings
    store = RecordStore(root)
    manifest = _resolve(store, environment)
    pinned = manifest.environment_version
    second = _resolve(store, other).environment_version if other else None
    if problems := qrels_module.invisible(store, manifest, queries):
        raise runners.EvaluationError("the qrels do not fit this Environment version:\n" + "\n".join(problems))
    served = sorted(sources or {query.source for query in queries if query.source})
    if not served:
        raise runners.EvaluationError("the qrels name no Source; say which Sources the Retrievers serve")
    names = list(dict.fromkeys([baseline, *retrievers]))
    make = runners.services(root, served, settings, registry)
    relevance = runners.run_relevance(make, pinned, queries, names)
    invariance = runners.run_invariance(make, store, pinned, second, queries, names) if second else None
    latency = runners.run_latency(make, pinned, queries, names)
    verdicts = {}
    for name in names:
        if name == baseline:
            continue
        judged = gating.judge(name, relevance, invariance, latency, budget_ms, baseline)
        verdicts[name] = {"passed": gating.passed(judged), "gates": [asdict(gate) for gate in judged]}
    return {
        "kind": KIND, "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "data_root": str(root), "environment_version": pinned,
        "qrels": {"queries": len(queries), "methods": qrels_module.methods(queries),
                  "as_of": sorted({query.as_of.isoformat() for query in queries}),
                  "sources": sorted({query.source or "every Source" for query in queries})},
        "served_sources": served, "baseline": baseline, "retrievers": names, "budget_ms": budget_ms,
        # What the services ran with: these settings, each Retriever served to ``served``.
        "settings": settings.report(),
        # Names the harness built from a registry passed to it, not from ``RETRIEVERS``.
        "custom_retrievers": [name for name in names
                              if registry is not None and registry.get(name) is not RETRIEVERS.get(name)],
        "relevance": relevance, "invariance": invariance, "latency": latency, "gates": verdicts,
    }
