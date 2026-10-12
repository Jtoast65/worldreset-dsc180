"""The target allocation matches the capstone guide's matrix."""

from __future__ import annotations

from pathlib import Path

from question_pipeline.allocation import SHARES, TARGETS, TOTAL, allocation_gaps
from worldreset.questions import DOMAINS, check_questions

EXAMPLES = Path(__file__).resolve().parents[1] / "questions" / "examples.jsonl"


def test_the_matrix_adds_up() -> None:
    assert set(SHARES) == set(DOMAINS)
    by_type = [sum(shares[i] for shares in SHARES.values()) for i in range(3)]
    assert by_type == [50, 35, 15]
    assert sum(TARGETS.values()) == TOTAL
    assert (TARGETS[("Macro & monetary", "judgmental")], TARGETS[("Energy & commodities", "quant")]) == (40, 25)


def test_gaps_count_what_a_set_still_needs() -> None:
    questions, _ = check_questions(EXAMPLES.read_text().splitlines(), sources={"bls", "fed-fomc"})
    gaps = allocation_gaps(questions)
    assert gaps[("Macro & monetary", "judgmental")] == 40 - 2      # two judgmental examples
    assert gaps[("Macro & monetary", "quant")] == 50 - 1
    assert ("Law & regulation", "quant") not in gaps                # a 0% cell, already met
    assert all(kind != "qa" for _, kind in gaps)                    # QA is on hold
    # A smaller set scales the targets: 40 of 1,000 is 0 of 10, so two are over.
    assert allocation_gaps(questions, total=10)[("Macro & monetary", "judgmental")] == -2
