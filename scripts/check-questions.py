"""Check a question file: the format of every line and what the set must satisfy.

    uv run python scripts/check-questions.py questions.jsonl
    uv run python scripts/check-questions.py questions.jsonl --allow-unregistered

The format and the checks are in ``src/worldreset/questions/`` (``model.py``, ``checks.py``);
``tests/questions/examples.jsonl`` holds worked examples. An authority must name a registered
Source; ``--allow-unregistered`` reports one that is not yet registered as a warning, while the
Sources are still being built. Prints one line per problem and a summary; exits 1 on any error.
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from worldreset.adapters.registry import source_ids
from worldreset.questions import check_questions


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path, help="a JSON-lines question file")
    parser.add_argument("--allow-unregistered", action="store_true",
                        help="an authority Source that is not registered yet is a warning, not an error")
    args = parser.parse_args()
    questions, problems = check_questions(args.file.read_text().splitlines(), sources=source_ids(),
                                          allow_unregistered=args.allow_unregistered)
    for problem in problems:
        print(problem)
    severities = Counter(problem.severity for problem in problems)
    types = Counter(question.type for question in questions)
    print(f"{len(questions)} questions read ({', '.join(f'{n} {t}' for t, n in sorted(types.items())) or 'none'}); "
          f"{severities['error']} errors, {severities['warning']} warnings")
    if severities["error"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
