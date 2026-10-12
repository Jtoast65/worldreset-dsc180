"""Questions as files: the format a question set is written in, and the checks it must pass.

A question file is JSON lines, one Question per line (CONTEXT.md, Tasks). ``model.py`` reads a
line into a typed ``Question``; ``checks.py`` lists everything wrong with a set of them;
``scripts/check-questions.py`` runs both over a file. Judgmental and quant Questions only: the
QA format is not fixed yet. ``tests/questions/examples.jsonl`` holds worked examples.
"""

from worldreset.questions.checks import Problem, check_questions
from worldreset.questions.model import (
    ANSWER_KINDS,
    DOMAINS,
    QUESTION_TYPES,
    Answer,
    Authority,
    Question,
    QuestionFormatError,
    Target,
    parse_question,
)

__all__ = ["ANSWER_KINDS", "DOMAINS", "QUESTION_TYPES", "Answer", "Authority", "Problem", "Question",
           "QuestionFormatError", "Target", "check_questions", "parse_question"]
