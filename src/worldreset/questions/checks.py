"""Everything wrong with a question set, line by line.

``check_questions`` reads each line (``model.parse_question``) and checks what one line can say
about itself and what only the whole set can (duplicate ids). An error makes the set unusable;
a warning is reported and does not. Checked:

- the format: required keys, types, times with a zone;
- the type and its answer: judgmental with ``binary``, ``options`` (at least two, distinct) or
  ``brackets`` (ascending edges, a unit); quant with ``quantiles`` (ascending levels strictly
  between 0 and 1, a unit) and at least one target; QA is refused until its format is fixed;
- the time order: opening, then each Prediction time (ascending, distinct), then every
  scheduled resolution; all inside the replay window, 2017-01-01 to 2026-08-31 (UTC);
- the authority: a registered Source (an unregistered one is an error, or a warning with
  ``allow_unregistered`` while the Sources are still being built), filters that locate its
  Record, a payload key and a version (``first`` or ``latest``);
- the domain, and a unique id.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from typing import Literal

from worldreset.questions.model import (
    ANSWER_KINDS,
    DOMAINS,
    VERSIONS,
    Question,
    QuestionFormatError,
    parse_question,
)

REPLAY_START = datetime(2017, 1, 1, tzinfo=UTC)
REPLAY_END = datetime(2026, 8, 31, 23, 59, 59, 999999, tzinfo=UTC)
_ID = re.compile(r"[a-z0-9][a-z0-9._-]*")


@dataclass(frozen=True)
class Problem:
    line: int
    question_id: str | None
    severity: Literal["error", "warning"]
    message: str

    def __str__(self) -> str:
        where = f"line {self.line}" + (f" ({self.question_id})" if self.question_id else "")
        return f"{where}: {self.severity}: {self.message}"


def _answer_problems(question: Question) -> list[str]:
    answer, problems = question.answer, []
    kinds = ANSWER_KINDS[question.type]
    if answer.kind not in kinds:
        return [f"a {question.type} answer is {' or '.join(kinds)}, not {answer.kind!r}"]
    if answer.kind == "options":
        names = [str(option).strip() for option in answer.options]
        if len(names) < 2 or not all(names) or len(set(names)) != len(names):
            problems.append("options must list at least two distinct, non-empty outcomes")
    if answer.kind in ("brackets", "quantiles") and not (isinstance(answer.unit, str) and answer.unit.strip()):
        problems.append(f"{answer.kind} need the unit of their values")
    if answer.kind == "brackets" and (not answer.edges or any(b <= a for a, b in pairwise(answer.edges))):
        problems.append("brackets need edges in strictly ascending order")
    if answer.kind == "quantiles" and (len(answer.levels) < 3 or any(not 0 < level < 1 for level in answer.levels)
                                       or any(b <= a for a, b in pairwise(answer.levels))):
        problems.append("quantiles need at least three ascending levels strictly between 0 and 1")
    return problems


def _time_problems(question: Question) -> list[str]:
    problems = []
    times = question.prediction_times
    if any(b <= a for a, b in pairwise(times)):
        problems.append("prediction_times must be ascending and distinct")
    if times[0] < question.opens_at:
        problems.append("the first Prediction time is before opens_at")
    if question.type == "quant":
        if not question.targets:
            problems.append("a quant Question needs at least one target (one per horizon)")
        resolutions = [target.resolves_by for target in question.targets]
        if resolutions and max(resolutions) != question.resolves_by:
            problems.append("resolves_by must be the last target's resolves_by")
    else:
        if question.targets:
            problems.append("targets belong to quant Questions only")
        resolutions = [question.resolves_by]
    if min([question.resolves_by, *resolutions]) <= times[-1]:
        problems.append("every resolution must come after the last Prediction time")
    every = [question.opens_at, *times, question.resolves_by, *resolutions]
    if min(every) < REPLAY_START or max(every) > REPLAY_END:
        problems.append("opens and resolves outside the replay window 2017-01-01..2026-08-31")
    return problems


def check_questions(lines: Iterable[str], *, sources: Collection[str],
                    allow_unregistered: bool = False) -> tuple[list[Question], list[Problem]]:
    """The Questions read from ``lines`` (a question file's text lines) and every problem found.

    ``sources`` are the registered Source ids an authority may name. Blank lines are skipped;
    a line that cannot be read gives one error and no Question.
    """
    questions: list[Question] = []
    problems: list[Problem] = []
    seen: dict[str, int] = {}
    for number, text in enumerate(lines, start=1):
        if not text.strip():
            continue
        raw_id = None
        try:
            line = json.loads(text)
            raw_id = line.get("id") if isinstance(line, dict) else None
            if isinstance(line, dict) and line.get("type") == "qa":
                raise QuestionFormatError("QA Questions are on hold until their format and judging are fixed")
            if isinstance(line, dict) and line.get("type") not in (None, *ANSWER_KINDS):
                raise QuestionFormatError(f"type must be judgmental or quant, not {line.get('type')!r}")
            question = parse_question(line)
        except (json.JSONDecodeError, QuestionFormatError) as error:
            problems.append(Problem(number, raw_id if isinstance(raw_id, str) else None, "error", str(error)))
            continue

        def report(message: str, severity: Literal["error", "warning"] = "error",
                   number: int = number, question: Question = question) -> None:
            problems.append(Problem(number, question.id, severity, message))

        if not _ID.fullmatch(question.id):
            report("id must be lower-case letters, digits, '.', '_' or '-'")
        if question.id in seen:
            report(f"id repeats line {seen[question.id]}")
        seen.setdefault(question.id, number)
        if question.domain not in DOMAINS:
            report(f"domain must be one of: {'; '.join(DOMAINS)}")
        for message in _answer_problems(question) + _time_problems(question):
            report(message)
        authority = question.authority
        if authority.source not in sources:
            report(f"authority source {authority.source!r} is not a registered Source",
                   "warning" if allow_unregistered else "error")
        if not authority.locate and not any(target.locate for target in question.targets):
            report("authority.locate must give the filters that find the resolving Record")
        if authority.version not in VERSIONS:
            report(f"authority.version must be {' or '.join(VERSIONS)}")
        questions.append(question)
    return questions, problems
