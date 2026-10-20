"""The question-generation pipeline: from candidates to an accepted question set.

The capstone guide (tab Question taxonomy, "Goal") sets the task: a reproducible pipeline that
generates judgmental and quant questions whose quality is comparable to real prediction markets
and forecasting platforms, and a set of 1,000 accepted questions allocated by domain and type.
Its stages, in the guide's words: generate candidates, validate their time context and
resolution or scoring rules, remove duplicates, review quality, and select questions to meet the
target allocation. QA questions are on hold until their format and judging are fixed.

What is fixed here, and what is yours to build:

- The output format and its checks are WorldReset's: ``worldreset.questions`` (JSON lines, one
  Question per line) and ``scripts/check-questions.py``. Every set the pipeline hands over passes
  them.
- The target allocation is ``allocation.py``: the guide's matrix as counts of a 1,000-question
  set, and ``allocation_gaps`` to compare a set with it.
- The provisional Politics QA vertical slice lives under ``qa``. Its candidate format remains
  private to this pipeline and does not make QA an accepted ``worldreset.questions`` type.
- The stages are this package's to build, one module per stage (for example ``generate.py``,
  ``validate.py``, ``deduplicate.py``, ``review.py``, ``select.py``), with their tests under
  ``tests/question_pipeline/``.

Dependencies the pipeline needs (an LLM client, embeddings for deduplication) go in the
``questions`` dependency group (``uv add --group questions <package>``), so the environment itself
never depends on them; ``uv sync --group questions`` installs them. Keys come from the
environment (``.env`` is git-ignored), never from code. Working files go under the git-ignored
``data/questions/``; an accepted set and its review results go under ``question_sets/``.
"""
