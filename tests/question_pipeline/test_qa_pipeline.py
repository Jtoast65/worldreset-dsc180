"""The staged QA pipeline resumes, deduplicates, reviews and selects without network access."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from question_pipeline.qa.llm import FakeJSONModel
from question_pipeline.qa.pipeline import DIMENSIONS, PipelineConfig, PipelineError, QAPipeline


def qa_candidate(number: int) -> dict:
    sub_questions = []
    for index, (date, weight) in enumerate(
        (("2025-08-01T00:00:00Z", 0.34), ("2025-10-01T00:00:00Z", 0.33),
         ("2026-02-01T00:00:00Z", 0.33)),
        start=1,
    ):
        sub_questions.append(
            {
                "id": f"sq-{index}",
                "title": f"Will agenda{number} milestone {index} occur?",
                "resolution_criteria": "Resolves Yes if the named official action is recorded.",
                "resolves_by": date,
                "answer": {"kind": "binary"},
                "authority": {
                    "source": "congress-gov-billstatus",
                    "locate": {"bill_id": f"demo-{number}-{index}"},
                    "value": "status",
                    "version": "latest",
                },
                "weight": weight,
                "if_unresolved": "N/A if no official record appears by 2026-03-01.",
            }
        )
    return {
        "schema_version": "qa-candidate-v0",
        "id": f"politics-qa-{number:02d}",
        "type": "qa",
        "domain": "Politics & elections",
        "class": "legislative-agenda",
        "title": f"How far will legislative agenda{number} advance?",
        "background": "A public legislative package has an announced timetable.",
        "opens_at": "2025-02-01T00:00:00Z",
        "prediction_times": ["2025-02-01T00:00:00Z"],
        "resolves_by": "2026-02-01T00:00:00Z",
        "answer": {"kind": "synthesis", "max_words": 500},
        "evidence": [
            {
                "source": "forecast-news",
                "record_id": "forecast-news:agenda",
                "available_at": "2025-02-01T00:00:00Z",
                "supports": "The public package and timetable.",
            }
        ],
        "sub_questions": sub_questions,
    }


def pipeline(tmp_path: Path, count: int, handler, *, threshold: float = 1.0) -> QAPipeline:
    evidence = tmp_path / "evidence.json"
    evidence.write_text(
        json.dumps(
            {
                "as_of": "2025-02-01T00:00:00Z",
                "records": [
                    {
                        "source": "forecast-news",
                        "record_id": "forecast-news:agenda",
                        "available_at": "2025-02-01T00:00:00Z",
                        "text": "A legislative package and timetable were announced.",
                    }
                ],
            }
        )
    )
    authorities = tmp_path / "authorities.json"
    authorities.write_text(
        json.dumps(
            {
                "registered": ["forecast-news"],
                "planned": ["congress-gov-billstatus", "federal-register-xml"],
            }
        )
    )
    config = PipelineConfig(
        evidence,
        authorities,
        tmp_path / "output",
        candidate_count=count,
        select_count=min(5, count),
        seed=17,
        similarity_threshold=threshold,
    )
    return QAPipeline(config, FakeJSONModel(handler=handler))


def review_value() -> dict:
    return {
        "scores": {dimension: 4 for dimension in DIMENSIONS},
        "reasons": {dimension: "Meets the pilot criterion." for dimension in DIMENSIONS},
        "summary": "A strong provisional candidate.",
    }


def test_end_to_end_fake_run_outputs_twenty_candidates_and_five_selections(tmp_path: Path) -> None:
    candidates = [qa_candidate(index) for index in range(1, 21)]

    def handler(system: str, user: str):
        if system.startswith("You design"):
            return {"candidates": candidates}
        if system.startswith("Decide whether"):
            return {"duplicate": False, "rationale": "The policy targets are distinct."}
        return review_value()

    qa = pipeline(tmp_path, 20, handler)
    assert qa.run() == "awaiting_human_review"
    assert len(qa.model.calls) == 21  # one generation plus one automated review per candidate
    assert len(qa.generate()) == 20
    assert len(qa.model.calls) == 21  # completed generation resumed without another model call

    reviews = [json.loads(line) for line in qa.human_review_path.read_text().splitlines()]
    for row in reviews:
        row.update(review_value(), reviewer="expert-1", reviewed_at="2026-10-16T12:00:00Z")
    qa.human_review_path.write_text("".join(json.dumps(row) + "\n" for row in reviews))
    accepted = qa.select()

    assert len(accepted) == 5
    assert all(item["pilot_status"] == "provisional" for item in accepted)
    assert all(item["promotion_blockers"] == ["authority_planned"] for item in accepted)
    assert len(qa.rejected_path.read_text().splitlines()) == 15
    manifest = json.loads(qa.manifest_path.read_text())
    assert manifest["stages"]["select"] == {
        "status": "complete",
        "completed_at": manifest["stages"]["select"]["completed_at"],
        "outputs": ["accepted.jsonl", "rejected.jsonl"],
        "accepted": 5,
        "requested": 5,
        "shortfall": 0,
    }
    assert "api_key" not in qa.manifest_path.read_text().lower()


def test_exact_and_semantic_duplicates_are_recorded(tmp_path: Path) -> None:
    first = qa_candidate(1)
    exact = deepcopy(first)
    exact["id"] = "politics-qa-02"
    semantic = qa_candidate(3)
    semantic["title"] = "How far will legislative package one move forward?"

    def handler(system: str, user: str):
        if system.startswith("You design"):
            return {"candidates": [first, exact, semantic]}
        return {"duplicate": True, "rationale": "They ask about the same package and milestones."}

    qa = pipeline(tmp_path, 3, handler, threshold=0.0)
    qa.generate()
    qa.validate()
    decisions = qa.deduplicate()
    assert any(item["method"] == "exact" and item["right_id"] == "politics-qa-02"
               for item in decisions)
    assert any(item["method"] == "semantic" and item["right_id"] == "politics-qa-03"
               for item in decisions)


def test_evidence_bundle_refuses_future_records_before_any_model_call(tmp_path: Path) -> None:
    qa = pipeline(tmp_path, 1, lambda _system, _user: {"candidates": [qa_candidate(1)]})
    evidence = json.loads(qa.config.evidence_file.read_text())
    evidence["records"][0]["available_at"] = "2025-02-02T00:00:00Z"
    qa.config.evidence_file.write_text(json.dumps(evidence))
    try:
        QAPipeline(qa.config, FakeJSONModel(responses=[]))
    except PipelineError as error:
        assert "becomes visible after evidence.as_of" in str(error)
    else:
        raise AssertionError("future evidence was accepted")


def test_selection_waits_for_complete_human_review(tmp_path: Path) -> None:
    qa = pipeline(
        tmp_path,
        1,
        lambda system, _user: {"candidates": [qa_candidate(1)]}
        if system.startswith("You design")
        else review_value(),
    )
    qa.run()
    try:
        qa.select()
    except PipelineError as error:
        assert "human review is incomplete" in str(error)
    else:
        raise AssertionError("selection ran without human signoff")
