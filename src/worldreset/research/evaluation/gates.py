"""The three gates a Retriever must pass before a Source makes it its default.

1. **Relevance**: mean nDCG@10 and mean recall@50 not below the baseline's (exact BM25) on
   the same qrels.
2. **Invariance**: every query gives the identical response in two Environment versions
   that differ only after its As-of time.
3. **Latency**: p95 of one search over distinct queries within the budget the caller gives.

A gate that could not be judged (no second Environment version, no budget) fails: a missing
measurement is never a pass.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

BASELINE = "exact-bm25"
EPSILON = 1e-9          # equal means compare equal despite floating-point summation order


@dataclass(frozen=True)
class Gate:
    name: str           # "relevance", "invariance" or "latency"
    passed: bool
    detail: str


def relevance_gate(candidate: dict[str, Any], baseline: dict[str, Any], baseline_name: str = BASELINE) -> Gate:
    ndcg, recall = candidate["ndcg@10"], candidate["recall@50"]
    base_ndcg, base_recall = baseline["ndcg@10"], baseline["recall@50"]
    passed = ndcg >= base_ndcg - EPSILON and recall >= base_recall - EPSILON
    return Gate("relevance", passed, f"nDCG@10 {ndcg:.3f} vs {base_ndcg:.3f}, recall@50 {recall:.3f} vs "
                                     f"{base_recall:.3f} ({baseline_name})")


def invariance_gate(name: str, invariance: dict[str, Any] | None) -> Gate:
    if invariance is None:
        return Gate("invariance", False, "not run: name a second Environment version (--invariance-against)")
    if invariance["problems"]:
        return Gate("invariance", False, "not judged: " + "; ".join(invariance["problems"]))
    result = invariance["retrievers"][name]
    detail = f"{result['identical']} of {result['queries']} searches identical against {invariance['other']}"
    if result["differences"]:
        first = result["differences"][0]
        detail += f"; first difference: {first['id']} ({', '.join(first['fields'])})"
    return Gate("invariance", result["identical"] == result["queries"], detail)


def latency_gate(latency: dict[str, Any], budget_ms: float | None) -> Gate:
    p95 = latency["p95_ms"]
    if budget_ms is None:
        return Gate("latency", False, f"p95 {p95:.0f} ms, no budget given (--budget-ms)")
    return Gate("latency", p95 <= budget_ms, f"p95 {p95:.0f} ms vs budget {budget_ms:.0f} ms "
                                             f"over {latency['queries']} distinct queries")


def judge(name: str, relevance: dict[str, dict[str, Any]], invariance: dict[str, Any] | None,
          latency: dict[str, dict[str, Any]], budget_ms: float | None, baseline: str = BASELINE) -> list[Gate]:
    """The three gates for making ``name`` the default instead of ``baseline``."""
    return [relevance_gate(relevance[name], relevance[baseline], baseline),
            invariance_gate(name, invariance),
            latency_gate(latency[name], budget_ms)]


def passed(gates: list[Gate]) -> bool:
    return bool(gates) and all(gate.passed for gate in gates)
