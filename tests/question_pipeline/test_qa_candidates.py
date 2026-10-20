"""The provisional QA candidate contract and its deterministic hard gates."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest

from question_pipeline.qa import (
    AuthorityRegistry,
    QACandidateFormatError,
    parse_qa_candidate,
    qa_candidate_json,
    validate_candidate,
)

OPEN = datetime(2025, 2, 1, tzinfo=UTC)
AUTHORITIES = AuthorityRegistry(
    registered=frozenset({"forecast-news"}),
    planned=frozenset({"congress-gov-billstatus", "federal-register-xml"}),
)


def candidate(identifier: str = "politics-qa-01") -> dict:
    sub_questions = []
    for index, (month, weight) in enumerate(((8, 0.34), (10, 0.33), (2, 0.33)), start=1):
        year = 2025 if index < 3 else 2026
        sub_questions.append(
            {
                "id": f"sq-{index}",
                "title": f"Will milestone {index} occur?",
                "resolution_criteria": f"Resolves Yes if official milestone {index} is recorded.",
                "resolves_by": f"{year}-{month:02d}-01T00:00:00Z",
                "answer": {"kind": "binary"},
                "authority": {
                    "source": "congress-gov-billstatus",
                    "locate": {"bill_id": f"demo-{index}"},
                    "value": "status",
                    "version": "latest",
                },
                "weight": weight,
                "if_unresolved": "N/A if the official record is unavailable by 2026-03-01.",
            }
        )
    return {
        "schema_version": "qa-candidate-v0",
        "id": identifier,
        "type": "qa",
        "domain": "Politics & elections",
        "class": "legislative-agenda",
        "title": "How far will the legislative agenda advance, and through which route?",
        "background": "The legislature is considering a bounded package of measures.",
        "opens_at": "2025-02-01T00:00:00Z",
        "prediction_times": ["2025-02-01T00:00:00Z"],
        "resolves_by": "2026-02-01T00:00:00Z",
        "answer": {"kind": "synthesis", "max_words": 500},
        "evidence": [
            {
                "source": "forecast-news",
                "record_id": "forecast-news:agenda",
                "available_at": "2025-02-01T00:00:00Z",
                "supports": "The package and its announced timetable.",
            }
        ],
        "sub_questions": sub_questions,
    }


def messages(value: dict) -> list[str]:
    return [item.message for item in validate_candidate(parse_qa_candidate(value), AUTHORITIES)]


def test_candidate_round_trips_without_loss() -> None:
    value = candidate()
    parsed = parse_qa_candidate(value)
    assert qa_candidate_json(parsed) == value
    findings = validate_candidate(parsed, AUTHORITIES)
    assert not [item for item in findings if item.severity == "error"]
    assert {item.code for item in findings} == {"authority_planned"}


def test_available_at_equal_to_open_is_valid_but_one_microsecond_later_leaks() -> None:
    equal = candidate()
    assert not any("becomes visible after" in item for item in messages(equal))
    future = candidate()
    future["evidence"][0]["available_at"] = (
        OPEN + timedelta(microseconds=1)
    ).isoformat().replace("+00:00", "Z")
    assert any("becomes visible after" in item for item in messages(future))


@pytest.mark.parametrize(
    "change, expected",
    [
        (lambda item: item.update(authority={"source": "x"}), "parent has no Outcome authority"),
        (lambda item: item["sub_questions"].pop(), "three to eight"),
        (lambda item: item["sub_questions"].append(deepcopy(item["sub_questions"][0])), "ids must be unique"),
        (lambda item: item["sub_questions"][0].update(weight=0.5), "weights must sum to 1"),
        (lambda item: item["sub_questions"][0]["answer"].update(kind="essay"), "answer kind must"),
        (lambda item: item.update(resolves_by="2026-01-01T00:00:00Z"), "last sub-question"),
        (lambda item: item.update(resolves_by="2025-07-01T00:00:00Z"), "6 to 24"),
        (lambda item: item.update(title="Forecast of an agenda"), "grammatical question"),
        (lambda item: item.update(**{"class": "short topical class"}), "specific topical"),
    ],
)
def test_hard_rules_name_the_problem(change, expected: str) -> None:
    value = candidate()
    change(value)
    assert any(expected in item for item in messages(value)), messages(value)


def test_registered_planned_and_unknown_authorities_are_distinct() -> None:
    registered = candidate()
    for item in registered["sub_questions"]:
        item["authority"]["source"] = "forecast-news"
    assert not validate_candidate(parse_qa_candidate(registered), AUTHORITIES)

    planned = validate_candidate(parse_qa_candidate(candidate()), AUTHORITIES)
    assert all(item.severity == "warning" for item in planned)

    unknown = candidate()
    unknown["sub_questions"][0]["authority"]["source"] = "made-up-source"
    findings = validate_candidate(parse_qa_candidate(unknown), AUTHORITIES)
    assert any(item.code == "authority_unknown" and item.severity == "error" for item in findings)


def test_missing_fallback_and_vague_locator_are_errors() -> None:
    value = candidate()
    value["sub_questions"][0]["authority"]["locate"] = {}
    value["sub_questions"][1]["if_unresolved"] = ""
    with pytest.raises(QACandidateFormatError, match="if_unresolved"):
        parse_qa_candidate(value)
    value["sub_questions"][1]["if_unresolved"] = "N/A after the deadline."
    assert any("needs filters" in item for item in messages(value))
