"""Command-line entry point for the provisional QA pipeline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from question_pipeline.qa.llm import FakeJSONModel, OpenAICompatibleModel
from question_pipeline.qa.pipeline import PipelineConfig, QAPipeline

STAGES = ("generate", "validate", "deduplicate", "auto-review", "review-pack", "select", "run")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--config", type=Path, required=True, help="pipeline JSON config")
    parser.add_argument("--force", action="store_true", help="rerun this stage and replace its artifact")
    args = parser.parse_args()
    model_stages = {"generate", "deduplicate", "auto-review", "run"}
    model = OpenAICompatibleModel.from_env() if args.stage in model_stages else FakeJSONModel()
    pipeline = QAPipeline(PipelineConfig.from_file(args.config), model)
    method = getattr(pipeline, args.stage.replace("-", "_"))
    result = method(force=args.force)
    summary = result if isinstance(result, str) else f"{len(result)} item(s)"
    print(json.dumps({"stage": args.stage, "result": summary, "output": str(pipeline.output)}))
