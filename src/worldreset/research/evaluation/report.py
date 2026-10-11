"""Print an evaluation (``harness.evaluate``) as a plain-text table, and save it as JSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from worldreset.research.evaluation.qrels import METHODS


def _number(value: float | None, digits: int = 3) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def render(result: dict[str, Any]) -> str:
    """The summary table, per-query numbers and one PASS/FAIL line per candidate Retriever."""
    names = result["retrievers"]
    relevance, latency, invariance = result["relevance"], result["latency"], result["invariance"]
    lines = [f"Retrieval evaluation of {', '.join(result['served_sources'])}",
             f"  store {result['data_root']}, Environment version {result['environment_version']}",
             f"  {result['qrels']['queries']} queries at As-of {', '.join(result['qrels']['as_of'])}",
             f"  qrels method: {', '.join(result['qrels']['methods'])}",
             f"  query Embedder: {result['settings']['embedder']['setting'] or 'none'}"
             + (f" ({result['settings']['embedder']['model']})" if result["settings"]["embedder"]["model"] else "")]
    if result["custom_retrievers"]:
        lines.append(f"  not from RETRIEVERS (a registry passed to the harness): {', '.join(result['custom_retrievers'])}")
    for method in result["qrels"]["methods"]:
        if method != "labelled":
            lines.append(f"  WARNING: {method} qrels are {METHODS[method]}; these numbers judge no Retriever.")
    width = max(len(name) for name in names) + 2
    lines += ["", (f"{'retriever':<{width}}{'nDCG@10':>9}{'recall@50':>11}{'recall@10':>11}{'judged@10':>11}"
                   f"{'p50 ms':>9}{'p95 ms':>9}  invariance")]
    for name in names:
        if invariance is None:
            same = "not run"
        elif invariance["problems"]:
            same = "not judged"
        else:
            checked = invariance["retrievers"][name]
            same = f"{checked['identical']}/{checked['queries']} identical"
        scores = relevance[name]
        lines.append(f"{name:<{width}}{_number(scores['ndcg@10']):>9}{_number(scores['recall@50']):>11}"
                     f"{_number(scores['recall@10']):>11}{_number(scores['judged@10'], 2):>11}"
                     f"{_number(latency[name]['p50_ms'], 1):>9}{_number(latency[name]['p95_ms'], 1):>9}  {same}")
    column = max(width, 13)
    lines += ["", "Per query, nDCG@10 / recall@50:", "id".ljust(12) + "".join(name.ljust(column) for name in names)]
    for row, first in enumerate(relevance[names[0]]["queries"]):
        cells = [f"{relevance[name]['queries'][row]['ndcg@10']:.2f} / {relevance[name]['queries'][row]['recall@50']:.2f}"
                 for name in names]
        lines.append(first["id"][:11].ljust(12) + "".join(cell.ljust(column) for cell in cells))
    if invariance is not None:
        lines += ["", f"Invariance: {result['environment_version']} against {invariance['other']}"]
        lines += [f"  {row['source']} at {row['as_of']}: {row['visible']} visible Records, later "
                  + ", ".join(f"{count} in {version}" for version, count in row["later"].items())
                  for row in invariance["corpora"]]
        lines += [f"  problem: {problem}" for problem in invariance["problems"]]
    for name, verdict in result["gates"].items():
        lines += ["", f"Gates for {name} against {result['baseline']}:"]
        lines += [f"  {'PASS' if gate['passed'] else 'FAIL'}  {gate['name']:<11}{gate['detail']}"
                  for gate in verdict["gates"]]
        lines.append(f"GATES {name}: {'PASS' if verdict['passed'] else 'FAIL'}")
    return "\n".join(lines)


def save(result: dict[str, Any], path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
