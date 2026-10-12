"""One Question as a line of a question file, read into typed values.

A line is one JSON object (keys below). Times are ISO 8601 with a zone and are read as UTC.

    {"id": "payrolls-2017-09", "type": "judgmental", "domain": "Macro & monetary", "class": "1",
     "title": "How many jobs did the US add in September 2017?",
     "background": "...", "resolution_criteria": "Resolves to the bracket that contains ...",
     "opens_at": "2017-09-22T00:00:00Z",
     "prediction_times": ["2017-09-22T00:00:00Z", "2017-09-29T00:00:00Z"],
     "resolves_by": "2017-10-06T12:30:00Z",
     "answer": {"kind": "brackets", "unit": "jobs", "edges": [0, 50000, 100000, 150000, 200000]},
     "authority": {"source": "bls", "locate": {"series": "CES0000000001", "reference_month": "2017-09"},
                   "value": "monthly_change", "version": "first"},
     "if_unresolved": "N/A if no first print appears by 2017-12-31."}

- ``type``: ``judgmental`` (a discrete outcome) or ``quant`` (a value of a named series at one or
  more horizons). QA is not accepted yet.
- ``domain``: one of ``DOMAINS``; ``class``: the question class it belongs to (a Table A id).
- ``opens_at``: when the Question opens; ``prediction_times``: the As-of times a Forecast is due,
  ascending; ``resolves_by``: when the outcome is scheduled to be public (a schedule, not a gate).
- ``answer``: what a Forecast gives, by ``kind``:
  - ``binary`` (judgmental): a probability that the statement in the title is true;
  - ``options`` (judgmental): probabilities over ``options``, a complete list of exclusive outcomes;
  - ``brackets`` (judgmental): probabilities over the ranges cut by ``edges`` (ascending numbers in
    ``unit``; each range includes its lower edge, the first runs from minus infinity, the last to
    plus infinity, so n edges make n + 1 brackets);
  - ``quantiles`` (quant): the values at ``levels`` (ascending, between 0 and 1) of the
    distribution of each target, in ``unit``.
- ``targets`` (quant only): one per horizon, ``{"label", "locate", "resolves_by"}``; ``locate``
  adds to the authority's ``locate`` what picks that target (for example its reference month).
- ``authority``: how the outcome is read from WorldReset: the Outcome authority ``source`` (a
  Source id), the filters that ``locate`` its Record, the payload key holding the ``value``, and
  which ``version`` settles it, ``first`` (the first print) or ``latest`` (the latest version
  visible when it resolves).
- ``if_unresolved``: when the Question resolves N/A instead.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

QUESTION_TYPES = ("judgmental", "quant")
ANSWER_KINDS = {"judgmental": ("binary", "options", "brackets"), "quant": ("quantiles",)}
DOMAINS = ("Macro & monetary", "Finance & crypto", "Companies", "Energy & commodities",
           "Politics & elections", "Law & regulation", "Geopolitics & conflict", "Health",
           "Weather & climate", "Science, tech & AI", "Society, culture & sports")
VERSIONS = ("first", "latest")
REQUIRED = ("id", "type", "domain", "class", "title", "resolution_criteria", "opens_at",
            "prediction_times", "resolves_by", "answer", "authority")
OPTIONAL = ("background", "targets", "if_unresolved")


class QuestionFormatError(ValueError):
    """A line that cannot be read as a Question; the message says which key and why."""


@dataclass(frozen=True)
class Answer:
    kind: str
    options: tuple[str, ...] = ()
    edges: tuple[float, ...] = ()
    levels: tuple[float, ...] = ()
    unit: str | None = None


@dataclass(frozen=True)
class Authority:
    source: str
    locate: Mapping[str, Any]
    value: str
    version: str


@dataclass(frozen=True)
class Target:
    label: str
    locate: Mapping[str, Any]
    resolves_by: datetime


@dataclass(frozen=True)
class Question:
    id: str
    type: str
    domain: str
    question_class: str
    title: str
    resolution_criteria: str
    opens_at: datetime
    prediction_times: tuple[datetime, ...]
    resolves_by: datetime
    answer: Answer
    authority: Authority
    background: str = ""
    targets: tuple[Target, ...] = ()
    if_unresolved: str = ""
    extra: Mapping[str, Any] = field(default_factory=dict)


def _time(value: Any, key: str) -> datetime:
    if not isinstance(value, str):
        raise QuestionFormatError(f"{key} must be an ISO time with its zone, e.g. 2017-09-22T00:00:00Z")
    try:
        parsed = datetime.fromisoformat(value)          # Python 3.11 reads a trailing Z
    except ValueError as error:
        raise QuestionFormatError(f"{key} {value!r} is not an ISO time") from error
    if parsed.tzinfo is None:
        raise QuestionFormatError(f"{key} {value!r} has no zone; add Z or an offset")
    return parsed.astimezone(UTC)


def _text(value: Any, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise QuestionFormatError(f"{key} must be non-empty text")
    return value.strip()


def _numbers(value: Any, key: str) -> tuple[float, ...]:
    if not isinstance(value, list) or not all(isinstance(item, (int, float)) and not isinstance(item, bool)
                                              for item in value):
        raise QuestionFormatError(f"{key} must be a list of numbers")
    return tuple(float(item) for item in value)


def _mapping(value: Any, key: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise QuestionFormatError(f"{key} must be an object")
    return dict(value)


def parse_question(line: Mapping[str, Any]) -> Question:
    """One question-file line as a ``Question``; raises ``QuestionFormatError`` naming the key."""
    if not isinstance(line, Mapping):
        raise QuestionFormatError("a line must be one JSON object")
    missing = [key for key in REQUIRED if key not in line]
    if missing:
        raise QuestionFormatError(f"missing {', '.join(missing)}")
    answer = _mapping(line["answer"], "answer")
    authority = _mapping(line["authority"], "authority")
    times = line["prediction_times"]
    if not isinstance(times, list) or not times:
        raise QuestionFormatError("prediction_times must be a non-empty list of times")
    targets = line.get("targets") or []
    if not isinstance(targets, list):
        raise QuestionFormatError("targets must be a list")
    return Question(
        id=_text(line["id"], "id"), type=_text(line["type"], "type"), domain=_text(line["domain"], "domain"),
        question_class=_text(str(line["class"]), "class"), title=_text(line["title"], "title"),
        resolution_criteria=_text(line["resolution_criteria"], "resolution_criteria"),
        opens_at=_time(line["opens_at"], "opens_at"),
        prediction_times=tuple(_time(item, "prediction_times") for item in times),
        resolves_by=_time(line["resolves_by"], "resolves_by"),
        answer=Answer(kind=_text(answer.get("kind"), "answer.kind"),
                      options=tuple(answer.get("options") or ()),
                      edges=_numbers(answer.get("edges", []), "answer.edges"),
                      levels=_numbers(answer.get("levels", []), "answer.levels"),
                      unit=answer.get("unit")),
        authority=Authority(source=_text(authority.get("source"), "authority.source"),
                            locate=_mapping(authority.get("locate", {}), "authority.locate"),
                            value=_text(authority.get("value"), "authority.value"),
                            version=_text(authority.get("version"), "authority.version")),
        background=str(line.get("background") or ""),
        targets=tuple(Target(label=_text(item.get("label"), "targets.label"),
                             locate=_mapping(item.get("locate", {}), "targets.locate"),
                             resolves_by=_time(item.get("resolves_by"), "targets.resolves_by"))
                      for item in (_mapping(target, "targets[]") for target in targets)),
        if_unresolved=str(line.get("if_unresolved") or ""),
        extra={key: value for key, value in line.items() if key not in REQUIRED + OPTIONAL})
