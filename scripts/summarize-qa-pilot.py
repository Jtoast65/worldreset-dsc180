"""Regenerate Q1 counts from a saved Politics QA pilot without model or network access."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def completed_review(row, review_version):
    rubric = row["rubric"]
    dimensions = set(rubric["criteria"])
    scores = row["scores"]
    reasons = row["reasons"]
    reviewed_at = row["reviewed_at"]
    if not reviewed_at:
        return False
    try:
        timestamp = datetime.fromisoformat(reviewed_at)
    except (TypeError, ValueError):
        return False
    return (
        timestamp.utcoffset() is not None
        and rubric["version"] == review_version
        and bool(dimensions)
        and set(scores) == set(reasons) == dimensions
        and all(type(score) is int and 1 <= score <= 5 for score in scores.values())
        and all(isinstance(reason, str) and reason.strip() for reason in reasons.values())
        and all(isinstance(row[field], str) and row[field].strip() for field in ("reviewer", "summary"))
    )


def summarize(bundle, run_name):
    run = bundle / run_name
    manifest = json.loads((run / "manifest.json").read_text())
    for name, expected in manifest["input_sha256"].items():
        actual = hashlib.sha256((bundle / f"{name}.json").read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Input hash differs from the saved manifest: {name}")

    candidates = read_rows(run / "candidates.jsonl")
    candidate_ids = {row["id"] for row in candidates}
    if len(candidate_ids) != len(candidates) or len(candidates) != manifest["candidate_count"]:
        raise ValueError("Candidate count or uniqueness differs from the saved manifest")

    findings = read_rows(run / "validation.jsonl")
    errors = [row for row in findings if row["severity"] == "error"]
    planned = [row for row in findings if row["code"] == "authority_planned"]
    valid = candidate_ids - {row["candidate_id"] for row in errors}
    planned_ids = {row["candidate_id"] for row in planned}
    decisions = read_rows(run / "duplicates.jsonl")
    duplicate_ids = {row["right_id"] for row in decisions if row["duplicate"] is True}
    reviews = read_rows(run / "human-review.jsonl")
    automated = read_rows(run / "auto-review.jsonl")
    review_ids = {row["candidate_id"] for row in reviews}
    if (
        not duplicate_ids <= valid
        or review_ids != valid - duplicate_ids
        or len(review_ids) != len(reviews)
        or review_ids != {row["candidate_id"] for row in automated}
        or len(duplicate_ids) != manifest["stages"]["deduplicate"]["duplicates"]
    ):
        raise ValueError("Review packet IDs conflict with the saved screening decisions")

    completed = sum(completed_review(row, manifest["review_version"]) for row in reviews)
    return {
        "run": run_name,
        "model": manifest["model"],
        "pipeline_version": manifest["pipeline_version"],
        "prompt_version": manifest["prompt_version"],
        "review_version": manifest["review_version"],
        "generated": len(candidate_ids),
        "passed_hard_validation": len(valid),
        "hard_errors": dict(Counter(row["code"] for row in errors)),
        "duplicate_pair_decisions": len(decisions),
        "duplicates_removed": len(duplicate_ids),
        "blinded_packets": len(review_ids),
        "planned_authority_warnings": len(planned),
        "candidates_with_planned_authority": len(candidate_ids & planned_ids),
        "review_packets_with_planned_authority": len(review_ids & planned_ids),
        "completed_blinded_reviews": completed,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--run", default="run-01")
    args = parser.parse_args()
    print(json.dumps(summarize(args.bundle, args.run), indent=2))
