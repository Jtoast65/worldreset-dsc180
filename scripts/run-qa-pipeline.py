"""Run one stage, or the resumable flow, of the provisional Politics QA pipeline.

    uv run python scripts/run-qa-pipeline.py run --config data/questions/politics-qa-v0/config.json

The config points to an evidence bundle, authority registry and output directory. Model credentials
come only from QUESTION_LLM_MODEL, QUESTION_LLM_API_KEY and optionally QUESTION_LLM_BASE_URL.
Tests use a fake model and never use the network.
"""

from __future__ import annotations

from question_pipeline.qa.cli import main

if __name__ == "__main__":
    main()
