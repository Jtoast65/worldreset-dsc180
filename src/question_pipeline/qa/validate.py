"""Deterministic hard gates for provisional QA candidates."""

from __future__ import annotations

import calendar
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from typing import Literal

from question_pipeline.qa.model import QA_DOMAIN, QA_TYPE, SCHEMA_VERSION, QACandidate
from worldreset.questions import Answer
from worldreset.questions.model import VERSIONS

_ID = re.compile(r"[a-z0-9][a-z0-9._-]*")
_ANSWER_KINDS = ("binary", "options", "brackets", "quantiles")


@dataclass(frozen=True)
class AuthorityRegistry:
    registered: frozenset[str]
    planned: frozenset[str]

    @classmethod
    def from_json(cls, value: Mapping[str, object]) -> AuthorityRegistry:
        registered = value.get("registered", [])
        planned = value.get("planned", [])
        if not isinstance(registered, list) or not all(isinstance(item, str) for item in registered):
            raise ValueError("authorities.registered must be a list of Source ids")
        if not isinstance(planned, list) or not all(isinstance(item, str) for item in planned):
            raise ValueError("authorities.planned must be a list of Source ids")
        overlap = set(registered) & set(planned)
        if overlap:
            raise ValueError(f"Source ids cannot be registered and planned: {sorted(overlap)}")
        return cls(frozenset(registered), frozenset(planned))


@dataclass(frozen=True)
class ValidationFinding:
    candidate_id: str
    severity: Literal["error", "warning"]
    code: str
    message: str

    def as_json(self) -> dict[str, str]:
        return {
            "candidate_id": self.candidate_id,
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
        }


def _add_months(value: datetime, months: int) -> datetime:
    year = value.year + (value.month - 1 + months) // 12
    month = (value.month - 1 + months) % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def _answer_problems(answer: Answer) -> list[str]:
    if answer.kind not in _ANSWER_KINDS:
        return [f"answer kind must be one of {', '.join(_ANSWER_KINDS)}"]
    problems = []
    if answer.kind == "options":
        names = [item.strip() for item in answer.options]
        if len(names) < 2 or not all(names) or len(set(names)) != len(names):
            problems.append("options need at least two distinct, non-empty outcomes")
    if answer.kind in ("brackets", "quantiles") and not (
        isinstance(answer.unit, str) and answer.unit.strip()
    ):
        problems.append(f"{answer.kind} need a unit")
    if answer.kind == "brackets" and (
        not answer.edges or any(later <= earlier for earlier, later in pairwise(answer.edges))
    ):
        problems.append("bracket edges must be strictly ascending")
    if answer.kind == "quantiles" and (
        len(answer.levels) < 3
        or any(not 0 < level < 1 for level in answer.levels)
        or any(later <= earlier for earlier, later in pairwise(answer.levels))
    ):
        problems.append("quantile levels need at least three ascending values between 0 and 1")
    return problems


def validate_candidate(
    candidate: QACandidate, authorities: AuthorityRegistry
) -> list[ValidationFinding]:
    """Return every hard error and non-blocking warning for one QA candidate."""
    findings: list[ValidationFinding] = []

    def report(code: str, message: str, severity: Literal["error", "warning"] = "error") -> None:
        findings.append(ValidationFinding(candidate.id, severity, code, message))

    if candidate.schema_version != SCHEMA_VERSION:
        report("schema_version", f"schema_version must be {SCHEMA_VERSION!r}")
    if candidate.type != QA_TYPE:
        report("type", f"type must be {QA_TYPE!r}")
    if candidate.domain != QA_DOMAIN:
        report("domain", f"domain must be {QA_DOMAIN!r} for this pilot")
    if not _ID.fullmatch(candidate.id):
        report("id", "id must contain lower-case letters, digits, '.', '_' or '-'")
    if not candidate.title.strip().endswith("?"):
        report("title_question", "title must be a grammatical question ending in '?'")
    if candidate.question_class.strip().lower() in {"short topical class", "topical class"}:
        report("class_placeholder", "class must be a specific topical classification")
    if "authority" in candidate.extra:
        report("parent_authority", "a QA parent has no Outcome authority")
    unexpected = sorted(set(candidate.extra) - {"authority"})
    if unexpected:
        report("unexpected_fields", f"unexpected candidate fields: {', '.join(unexpected)}")
    if candidate.answer.kind != "synthesis":
        report("answer_kind", "a QA answer kind must be 'synthesis'")
    if not 100 <= candidate.answer.max_words <= 2000:
        report("answer_length", "answer.max_words must be between 100 and 2000")
    if not candidate.prediction_times:
        report("prediction_times", "prediction_times must not be empty")
    else:
        if candidate.prediction_times[0] < candidate.opens_at:
            report("time_order", "the first Prediction time is before opens_at")
        if any(later <= earlier for earlier, later in pairwise(candidate.prediction_times)):
            report("time_order", "prediction_times must be ascending and distinct")
        last_prediction = candidate.prediction_times[-1]
        if not _add_months(last_prediction, 6) <= candidate.resolves_by <= _add_months(
            last_prediction, 24
        ):
            report("horizon", "the QA horizon must be 6 to 24 calendar months")
    if not candidate.evidence:
        report("evidence", "at least one generation-evidence Record is required")
    for item in candidate.evidence:
        if item.available_at > candidate.opens_at:
            report(
                "future_evidence",
                f"evidence {item.record_id!r} becomes visible after opens_at",
            )
    if not 3 <= len(candidate.sub_questions) <= 8:
        report("sub_question_count", "a QA candidate needs three to eight sub-questions")
    ids = [item.id for item in candidate.sub_questions]
    if len(ids) != len(set(ids)):
        report("sub_question_ids", "sub-question ids must be unique within the candidate")
    if any(not _ID.fullmatch(item.id) for item in candidate.sub_questions):
        report("sub_question_ids", "sub-question ids use lower-case letters, digits, '.', '_' or '-'")
    weights = [item.weight for item in candidate.sub_questions]
    if any(not math.isfinite(weight) or weight <= 0 for weight in weights):
        report("weights", "sub-question weights must be finite and positive")
    if weights and not math.isclose(sum(weights), 1.0, abs_tol=1e-6):
        report("weights", "sub-question weights must sum to 1")
    if candidate.sub_questions and max(item.resolves_by for item in candidate.sub_questions) != candidate.resolves_by:
        report("parent_resolution", "resolves_by must equal the last sub-question resolution")

    for item in candidate.sub_questions:
        if candidate.prediction_times and item.resolves_by <= candidate.prediction_times[-1]:
            report("sub_question_time", f"sub-question {item.id!r} resolves before prediction")
        if item.resolves_by > candidate.resolves_by:
            report("sub_question_time", f"sub-question {item.id!r} resolves after its parent")
        for problem in _answer_problems(item.answer):
            report("sub_question_answer", f"sub-question {item.id!r}: {problem}")
        authority = item.authority
        if authority.source in authorities.planned:
            report(
                "authority_planned",
                f"sub-question {item.id!r} uses planned Source {authority.source!r}",
                "warning",
            )
        elif authority.source not in authorities.registered:
            report(
                "authority_unknown",
                f"sub-question {item.id!r} uses unknown Source {authority.source!r}",
            )
        if not authority.locate:
            report(
                "authority_locate",
                f"sub-question {item.id!r} needs filters locating its resolving Record",
            )
        if authority.version not in VERSIONS:
            report(
                "authority_version",
                f"sub-question {item.id!r} authority.version must be {' or '.join(VERSIONS)}",
            )
        if not item.if_unresolved.strip():
            report(
                "if_unresolved", f"sub-question {item.id!r} needs explicit fallback criteria"
            )
    return findings


def validate_candidates(
    candidates: Iterable[QACandidate], authorities: AuthorityRegistry
) -> list[ValidationFinding]:
    """Validate a set, including candidate-id uniqueness."""
    items = list(candidates)
    findings = [finding for item in items for finding in validate_candidate(item, authorities)]
    seen: dict[str, int] = {}
    for index, item in enumerate(items, start=1):
        if item.id in seen:
            findings.append(
                ValidationFinding(
                    item.id,
                    "error",
                    "duplicate_id",
                    f"candidate id repeats item {seen[item.id]}",
                )
            )
        seen.setdefault(item.id, index)
    return findings
