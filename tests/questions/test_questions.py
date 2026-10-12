"""The question-file format and its checks, on the worked examples and on broken copies of them."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from worldreset.questions import check_questions

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = Path(__file__).parent / "examples.jsonl"
AUTHORITIES = {"bls", "fed-fomc"}          # the examples' Outcome authorities, as if registered


def lines() -> list[dict]:
    return [json.loads(line) for line in EXAMPLES.read_text().splitlines()]


def problems_of(*items: dict, sources=AUTHORITIES, **options) -> list[str]:
    return [f"{p.severity}: {p.message}" for p in
            check_questions([json.dumps(item) for item in items], sources=sources, **options)[1]]


def test_the_examples_pass() -> None:
    questions, problems = check_questions(EXAMPLES.read_text().splitlines(), sources=AUTHORITIES)
    assert not problems
    assert [(q.type, q.answer.kind) for q in questions] == [
        ("judgmental", "brackets"), ("judgmental", "options"), ("quant", "quantiles")]
    assert len(questions[2].targets) == 4 and questions[2].resolves_by == questions[2].targets[-1].resolves_by


def broken(index: int, **change) -> dict:
    item = lines()[index]
    for key, value in change.items():
        if value is None:
            item.pop(key)
        else:
            item[key] = value
    return item


@pytest.mark.parametrize("item, message", [
    (broken(0, title=None), "missing title"),
    (broken(0, type="qa"), "QA Questions are on hold"),
    (broken(0, type="forecast"), "type must be judgmental or quant"),
    (broken(0, domain="Sports"), "domain must be one of"),
    (broken(0, answer={"kind": "brackets", "unit": "jobs", "edges": [0, 0, 1]}), "strictly ascending"),
    (broken(0, answer={"kind": "quantiles", "unit": "jobs", "levels": [0.1, 0.5, 0.9]}), "a judgmental answer is"),
    (broken(1, answer={"kind": "options", "options": ["yes", "yes"]}), "at least two distinct"),
    (broken(2, answer={"kind": "quantiles", "unit": "percent", "levels": [0.5, 0.25, 1.0]}), "ascending levels"),
    (broken(2, targets=[]), "at least one target"),
    (broken(0, prediction_times=["2017-09-29T00:00:00Z", "2017-09-22T00:00:00Z"]), "ascending and distinct"),
    (broken(0, prediction_times=["2017-10-07T00:00:00Z"]), "after the last Prediction time"),
    (broken(0, opens_at="2016-12-01T00:00:00Z", prediction_times=["2016-12-02T00:00:00Z"]), "replay window"),
    (broken(0, opens_at="2017-09-22T00:00:00"), "has no zone"),
    (broken(0, authority={"source": "bls", "locate": {}, "value": "x", "version": "first"}), "authority.locate"),
    (broken(0, authority={"source": "bls", "locate": {"a": 1}, "value": "x", "version": "final"}), "first or latest"),
])
def test_each_rule_names_what_is_wrong(item: dict, message: str) -> None:
    assert any(message in problem for problem in problems_of(item)), problems_of(item)


def test_an_unregistered_authority_is_an_error_or_with_the_flag_a_warning() -> None:
    assert problems_of(lines()[0], sources=set()) == ["error: authority source 'bls' is not a registered Source"]
    assert problems_of(lines()[0], sources=set(), allow_unregistered=True) == [
        "warning: authority source 'bls' is not a registered Source"]


def test_a_repeated_id_is_an_error() -> None:
    assert any("id repeats line 1" in problem for problem in problems_of(lines()[0], lines()[0]))


def test_the_script_reports_and_exits_on_errors(tmp_path: Path) -> None:
    script = [sys.executable, str(ROOT / "scripts" / "check-questions.py")]
    run = subprocess.run([*script, str(EXAMPLES), "--allow-unregistered"], capture_output=True, text=True, check=False)
    assert run.returncode == 0 and "3 questions read (2 judgmental, 1 quant); 0 errors" in run.stdout
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps(broken(0, type="qa")) + "\n")
    run = subprocess.run([*script, str(bad)], capture_output=True, text=True, check=False)
    assert run.returncode == 1 and "line 1 (payrolls-2017-09): error: QA Questions are on hold" in run.stdout
