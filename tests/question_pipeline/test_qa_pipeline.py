"""The staged QA pipeline resumes, deduplicates, reviews and selects without network access."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from question_pipeline.qa.llm import FakeJSONModel
from question_pipeline.qa.pipeline import DIMENSIONS, PipelineConfig, PipelineError, QAPipeline
from question_pipeline.qa.review import REVIEW_RUBRIC, REVIEW_VERSION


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
            request = json.loads(user)
            contract = request["candidate_contract"]
            assert contract["domain"] == "Politics & elections"
            assert contract["prediction_times"] == ["exactly evidence_bundle.as_of"]
            assert request["required_focus"]
            assert set(contract["sub_questions"][0]) == {
                "id",
                "title",
                "resolution_criteria",
                "resolves_by",
                "answer",
                "authority",
                "weight",
                "if_unresolved",
            }
            assert "retrospective trivia" in system
            first, last = request["generation_batch"]["candidate_ordinals"]
            return {"candidates": candidates[first - 1:last]}
        if system.startswith("Decide whether"):
            return {"duplicate": False, "rationale": "The policy targets are distinct."}
        return review_value()

    qa = pipeline(tmp_path, 20, handler)
    assert qa.run() == "awaiting_human_review"
    assert len(qa.model.calls) == 40  # 20 generation calls plus 20 automated reviews
    assert len(qa.generate()) == 20
    assert len(qa.model.calls) == 40  # completed generation resumed without another model call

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
            request = json.loads(user)
            first_ordinal, last_ordinal = request["generation_batch"]["candidate_ordinals"]
            candidates = [first, exact, semantic]
            return {"candidates": candidates[first_ordinal - 1:last_ordinal]}
        return {"duplicate": True, "rationale": "They ask about the same package and milestones."}

    qa = pipeline(tmp_path, 3, handler, threshold=0.0)
    qa.generate()
    qa.validate()
    decisions = qa.deduplicate()
    assert any(item["method"] == "exact" and item["right_id"] == "politics-qa-02"
               for item in decisions)
    assert any(item["method"] == "semantic" and item["right_id"] == "politics-qa-03"
               for item in decisions)


def test_generation_repairs_a_schema_invalid_candidate(tmp_path: Path) -> None:
    invalid = qa_candidate(1)
    del invalid["background"]
    responses = [{"candidates": [invalid]}, {"candidates": [qa_candidate(1)]}]
    qa = pipeline(tmp_path, 1, lambda _system, _user: responses.pop(0))

    assert [candidate.id for candidate in qa.generate()] == ["politics-qa-01"]
    assert len(qa.model.calls) == 2
    captured = [json.loads(line) for line in qa.responses_path.read_text().splitlines()]
    assert [row["subject"] for row in captured] == [
        "batch-1-of-1-attempt-1",
        "batch-1-of-1-attempt-2",
    ]


def test_generation_pins_invariant_candidate_fields(tmp_path: Path) -> None:
    candidate = qa_candidate(1)
    candidate.update(
        schema_version="wrong",
        id="wrong",
        type="wrong",
        domain="wrong",
        opens_at="2030-01-01T00:00:00Z",
        prediction_times=["2030-01-01T00:00:00Z"],
        answer={"kind": "wrong"},
    )
    qa = pipeline(tmp_path, 1, lambda _system, _user: {"candidates": [candidate]})

    generated = qa.generate()[0]
    assert generated.id == "politics-qa-01"
    assert generated.domain == "Politics & elections"
    assert generated.question_class == "politics-qa"
    assert generated.opens_at.isoformat() == "2025-02-01T00:00:00+00:00"
    assert generated.answer.max_words == 500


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


def test_reviews_share_rubric_and_visible_evidence_without_auto_judgments(tmp_path: Path) -> None:
    def handler(system: str, user: str):
        if system.startswith("You design"):
            return {"candidates": [qa_candidate(1)]}
        request = json.loads(user)
        assert request["rubric"] == REVIEW_RUBRIC
        assert request["evidence_bundle"]["records"][0]["text"]
        value = review_value()
        value["summary"] = "AUTOMATED JUDGMENT MUST STAY BLINDED"
        return value

    qa = pipeline(tmp_path, 1, handler)
    qa.run()
    packet = json.loads(qa.human_review_path.read_text())
    assert packet["rubric"] == REVIEW_RUBRIC
    assert packet["evidence_bundle"] == qa.evidence
    assert len(packet["scores"]) == 9
    assert all(value is None for value in packet["scores"].values())
    assert all(value == "" for value in packet["reasons"].values())
    assert "AUTOMATED JUDGMENT" not in qa.human_review_path.read_text()
    assert json.loads(qa.manifest_path.read_text())["review_version"] == REVIEW_VERSION


@pytest.mark.parametrize("dimension", ["coverage", "integration", "feasibility"])
@pytest.mark.parametrize("field", ["scores", "reasons"])
def test_both_review_paths_require_new_scores_and_reasons(dimension: str, field: str) -> None:
    value = review_value()
    value.update(reviewer="expert-1", reviewed_at="2026-10-16T12:00:00Z")
    del value[field][dimension]
    with pytest.raises(PipelineError):
        QAPipeline._review(value, "politics-qa-01")
    assert not QAPipeline._human_review_complete(value)


@pytest.mark.parametrize("dimension", ["coverage", "integration", "feasibility"])
def test_low_new_dimension_rejects_high_mean_and_reports_shortfall(
    tmp_path: Path, dimension: str
) -> None:
    qa = pipeline(
        tmp_path, 1,
        lambda system, _user: {"candidates": [qa_candidate(1)]}
        if system.startswith("You design") else review_value(),
    )
    qa.run()
    row = json.loads(qa.human_review_path.read_text())
    row.update(review_value(), reviewer="expert-1", reviewed_at="2026-10-16T12:00:00Z")
    row["scores"] = dict.fromkeys(DIMENSIONS, 5)
    row["scores"][dimension] = 2
    assert sum(row["scores"].values()) / len(DIMENSIONS) > 4
    qa.human_review_path.write_text(json.dumps(row) + "\n")
    assert qa.select() == []
    assert json.loads(qa.rejected_path.read_text())["reasons"] == ["below_quality_threshold"]
    assert json.loads(qa.manifest_path.read_text())["stages"]["select"]["shortfall"] == 1


@pytest.mark.parametrize("key", ["pipeline_version", "prompt_version", "review_version"])
@pytest.mark.parametrize("missing", [False, True])
def test_incompatible_resume_preserves_artifacts(tmp_path: Path, key: str, missing: bool) -> None:
    qa = pipeline(tmp_path, 1, lambda _system, _user: {"candidates": [qa_candidate(1)]})
    qa.generate()
    manifest = json.loads(qa.manifest_path.read_text())
    if missing:
        del manifest[key]
    else:
        manifest[key] = "old-contract"
    qa.manifest_path.write_text(json.dumps(manifest))
    before = {path.name: path.read_bytes() for path in qa.output.iterdir() if path.is_file()}
    with pytest.raises(PipelineError, match="use a new output directory"):
        QAPipeline(qa.config, FakeJSONModel(responses=[]))
    assert before == {
        path.name: path.read_bytes() for path in qa.output.iterdir() if path.is_file()
    }


def test_compatible_run_resumes_without_model_calls(tmp_path: Path) -> None:
    qa = pipeline(tmp_path, 1, lambda _system, _user: {"candidates": [qa_candidate(1)]})
    qa.generate()
    resumed = QAPipeline(qa.config, FakeJSONModel(responses=[]))
    assert resumed.generate()[0].id == "politics-qa-01"
    assert resumed.model.calls == []
