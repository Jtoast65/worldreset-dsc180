"""Retrieval evaluation: may a Retriever become a Source's default?

Shared by every Source; a Source supplies only its qrels.

- ``qrels.py``: the judged-query file (query, As-of time, Source, graded relevant Record ids,
  provenance), its loader and validator, and a check that judged Records are visible.
- ``metrics.py``: nDCG@10, recall@50, judged@10, percentiles.
- ``runners.py``: relevance, future-only invariance and latency, each through real searches
  of ``ResearchService`` with the Retriever chosen per Source by trusted configuration,
  against a pinned Environment version.
- ``gates.py``: the three gates for switching a Source's default Retriever.
- ``harness.py`` and ``report.py``: one evaluation in one call; its text table and JSON.
- ``labelling.py``: from forecasting Questions to a labelling task, and filled labels to qrels.

The command lines that write qrels and run an evaluation are maintainer tooling.
"""

from __future__ import annotations

from worldreset.research.evaluation.gates import BASELINE, Gate, judge, passed
from worldreset.research.evaluation.harness import evaluate
from worldreset.research.evaluation.metrics import judged_at, ndcg_at, percentile, recall_at
from worldreset.research.evaluation.qrels import JudgedQuery, QrelsError, Query, load
from worldreset.research.evaluation.runners import (
    EvaluationError,
    PinnedStore,
    run_invariance,
    run_latency,
    run_relevance,
    services,
)

__all__ = ["BASELINE", "EvaluationError", "Gate", "JudgedQuery", "PinnedStore", "QrelsError", "Query", "evaluate",
           "judge", "judged_at", "load", "ndcg_at", "passed", "percentile", "recall_at", "run_invariance",
           "run_latency", "run_relevance", "services"]
