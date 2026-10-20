"""The provisional QA candidate contract used only by the generation pipeline.

This module deliberately does not extend :mod:`worldreset.questions`.  A QA candidate can be
promoted to that public contract only after its format and judging rules are approved.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from worldreset.questions import Answer, Authority

SCHEMA_VERSION = "qa-candidate-v0"
QA_TYPE = "qa"
QA_DOMAIN = "Politics & elections"


class QACandidateFormatError(ValueError):
    """A QA candidate cannot be read; the message names the invalid field."""


@dataclass(frozen=True)
class SynthesisAnswer:
    kind: str
    max_words: int


@dataclass(frozen=True)
class EvidenceRef:
    source: str
    record_id: str
    available_at: datetime
    supports: str


@dataclass(frozen=True)
class QASubQuestion:
    id: str
    title: str
    resolution_criteria: str
    resolves_by: datetime
    answer: Answer
    authority: Authority
    weight: float
    if_unresolved: str


@dataclass(frozen=True)
class QACandidate:
    schema_version: str
    id: str
    type: str
    domain: str
    question_class: str
    title: str
    background: str
    opens_at: datetime
    prediction_times: tuple[datetime, ...]
    resolves_by: datetime
    answer: SynthesisAnswer
    evidence: tuple[EvidenceRef, ...]
    sub_questions: tuple[QASubQuestion, ...]
    extra: Mapping[str, Any] = field(default_factory=dict)


REQUIRED = (
    "schema_version", "id", "type", "domain", "class", "title", "background", "opens_at",
    "prediction_times", "resolves_by", "answer", "evidence", "sub_questions",
)


def _mapping(value: Any, key: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise QACandidateFormatError(f"{key} must be an object")
    return dict(value)


def _list(value: Any, key: str) -> list[Any]:
    if not isinstance(value, list):
        raise QACandidateFormatError(f"{key} must be a list")
    return value


def _text(value: Any, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise QACandidateFormatError(f"{key} must be non-empty text")
    return value.strip()


def _time(value: Any, key: str) -> datetime:
    if not isinstance(value, str):
        raise QACandidateFormatError(f"{key} must be an ISO time with its zone")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise QACandidateFormatError(f"{key} {value!r} is not an ISO time") from error
    if parsed.tzinfo is None:
        raise QACandidateFormatError(f"{key} {value!r} has no zone; add Z or an offset")
    return parsed.astimezone(UTC)


def _numbers(value: Any, key: str) -> tuple[float, ...]:
    items = _list(value, key)
    if not all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in items):
        raise QACandidateFormatError(f"{key} must be a list of numbers")
    return tuple(float(item) for item in items)


def _answer(value: Any, key: str) -> Answer:
    item = _mapping(value, key)
    options = item.get("options") or []
    if not isinstance(options, list):
        raise QACandidateFormatError(f"{key}.options must be a list")
    unit = item.get("unit")
    if unit is not None and not isinstance(unit, str):
        raise QACandidateFormatError(f"{key}.unit must be text")
    return Answer(
        kind=_text(item.get("kind"), f"{key}.kind"),
        options=tuple(str(option).strip() for option in options),
        edges=_numbers(item.get("edges", []), f"{key}.edges"),
        levels=_numbers(item.get("levels", []), f"{key}.levels"),
        unit=unit,
    )


def _authority(value: Any, key: str) -> Authority:
    item = _mapping(value, key)
    return Authority(
        source=_text(item.get("source"), f"{key}.source"),
        locate=_mapping(item.get("locate", {}), f"{key}.locate"),
        value=_text(item.get("value"), f"{key}.value"),
        version=_text(item.get("version"), f"{key}.version"),
    )


def parse_qa_candidate(value: Mapping[str, Any]) -> QACandidate:
    """Read one plain-JSON QA candidate into typed values."""
    line = _mapping(value, "candidate")
    missing = [key for key in REQUIRED if key not in line]
    if missing:
        raise QACandidateFormatError(f"missing {', '.join(missing)}")
    times = _list(line["prediction_times"], "prediction_times")
    answer = _mapping(line["answer"], "answer")
    evidence = tuple(
        EvidenceRef(
            source=_text(item.get("source"), "evidence.source"),
            record_id=_text(item.get("record_id"), "evidence.record_id"),
            available_at=_time(item.get("available_at"), "evidence.available_at"),
            supports=_text(item.get("supports"), "evidence.supports"),
        )
        for item in (_mapping(entry, "evidence[]") for entry in _list(line["evidence"], "evidence"))
    )
    sub_questions = tuple(
        QASubQuestion(
            id=_text(item.get("id"), "sub_questions.id"),
            title=_text(item.get("title"), "sub_questions.title"),
            resolution_criteria=_text(
                item.get("resolution_criteria"), "sub_questions.resolution_criteria"
            ),
            resolves_by=_time(item.get("resolves_by"), "sub_questions.resolves_by"),
            answer=_answer(item.get("answer"), "sub_questions.answer"),
            authority=_authority(item.get("authority"), "sub_questions.authority"),
            weight=float(item.get("weight"))
            if isinstance(item.get("weight"), (int, float))
            and not isinstance(item.get("weight"), bool)
            else _bad_weight(),
            if_unresolved=_text(item.get("if_unresolved"), "sub_questions.if_unresolved"),
        )
        for item in (
            _mapping(entry, "sub_questions[]")
            for entry in _list(line["sub_questions"], "sub_questions")
        )
    )
    max_words = answer.get("max_words")
    if not isinstance(max_words, int) or isinstance(max_words, bool):
        raise QACandidateFormatError("answer.max_words must be an integer")
    return QACandidate(
        schema_version=_text(line["schema_version"], "schema_version"),
        id=_text(line["id"], "id"),
        type=_text(line["type"], "type"),
        domain=_text(line["domain"], "domain"),
        question_class=_text(str(line["class"]), "class"),
        title=_text(line["title"], "title"),
        background=_text(line["background"], "background"),
        opens_at=_time(line["opens_at"], "opens_at"),
        prediction_times=tuple(_time(item, "prediction_times") for item in times),
        resolves_by=_time(line["resolves_by"], "resolves_by"),
        answer=SynthesisAnswer(
            kind=_text(answer.get("kind"), "answer.kind"), max_words=max_words
        ),
        evidence=evidence,
        sub_questions=sub_questions,
        extra={key: item for key, item in line.items() if key not in REQUIRED},
    )


def _bad_weight() -> float:
    raise QACandidateFormatError("sub_questions.weight must be a number")


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _answer_json(answer: Answer) -> dict[str, Any]:
    result: dict[str, Any] = {"kind": answer.kind}
    if answer.options:
        result["options"] = list(answer.options)
    if answer.edges:
        result["edges"] = list(answer.edges)
    if answer.levels:
        result["levels"] = list(answer.levels)
    if answer.unit is not None:
        result["unit"] = answer.unit
    return result


def qa_candidate_json(candidate: QACandidate) -> dict[str, Any]:
    """Return the candidate as stable plain JSON suitable for one JSONL line."""
    return {
        "schema_version": candidate.schema_version,
        "id": candidate.id,
        "type": candidate.type,
        "domain": candidate.domain,
        "class": candidate.question_class,
        "title": candidate.title,
        "background": candidate.background,
        "opens_at": _iso(candidate.opens_at),
        "prediction_times": [_iso(item) for item in candidate.prediction_times],
        "resolves_by": _iso(candidate.resolves_by),
        "answer": {"kind": candidate.answer.kind, "max_words": candidate.answer.max_words},
        "evidence": [
            {
                "source": item.source,
                "record_id": item.record_id,
                "available_at": _iso(item.available_at),
                "supports": item.supports,
            }
            for item in candidate.evidence
        ],
        "sub_questions": [
            {
                "id": item.id,
                "title": item.title,
                "resolution_criteria": item.resolution_criteria,
                "resolves_by": _iso(item.resolves_by),
                "answer": _answer_json(item.answer),
                "authority": {
                    "source": item.authority.source,
                    "locate": dict(item.authority.locate),
                    "value": item.authority.value,
                    "version": item.authority.version,
                },
                "weight": item.weight,
                "if_unresolved": item.if_unresolved,
            }
            for item in candidate.sub_questions
        ],
        **dict(candidate.extra),
    }
