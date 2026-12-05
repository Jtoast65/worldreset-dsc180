"""Generate the baseline pilot's forecasting Questions as a WorldReset question file.

Quant Questions on a numeric Source are template-generated from the series itself, in the spirit
of GIFT-Eval's rolling windows: each business day with enough visible history becomes a Question
whose targets are the value 1, 3 and 5 business days later. No LLM is involved.

The output is JSON lines in the format of ``src/worldreset/questions/model.py`` and is intended to
pass ``scripts/check-questions.py``.

    python generate_pilot_questions.py --out pilot_questions.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import UTC, datetime

import httpx

API_URL = os.environ.get("WORLDRESET_API_URL", "http://127.0.0.1:18780") + "/v0/search"
API_KEY = os.environ.get("WORLDRESET_API_KEY", "dev-key")

LEVELS = [0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95]

# One entry per Source the pilot covers. ``catalogue_as_of`` is only used to enumerate the
# sample's business days while writing the file; it never reaches a forecaster.
SOURCES = {
    "treasury-rates": {
        "series_field": "tenor",
        "domain": "Macro & monetary",
        "horizons": [1, 3, 5],
        "min_history": 5,
        "catalogue_as_of": datetime(2018, 11, 5, tzinfo=UTC),
        "describe": lambda series: f"the US Treasury {series} par yield",
        "criteria": (
            "Resolves to the par yield for the {series} tenor on the target rate date, in percent, "
            "as the U.S. Treasury publishes it in its daily par yield curve. The Source declares no "
            "vintages, so the first print settles it. Score: mean pinball loss over the quantile "
            "levels, per target."
        ),
    },
    "ecb-fx": {
        "series_field": "currency",
        "domain": "Finance & crypto",
        "horizons": [1],
        "min_history": 4,
        "catalogue_as_of": datetime(2022, 3, 10, tzinfo=UTC),
        "describe": lambda series: f"the ECB euro reference rate for {series}",
        "criteria": (
            "Resolves to the ECB euro reference rate for {series} on the target rate date, as the ECB "
            "publishes it at 16:00 Frankfurt. This is a reference rate, not a market close. The Source "
            "declares no vintages, so the first print settles it. Score: mean pinball loss over the "
            "quantile levels, per target."
        ),
    },
}


def slug(text: str) -> str:
    """An id fragment matching the checks' pattern: lower case, digits, '.', '_' or '-'."""
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9._-]", "-", text.lower())).strip("-")


def read_source(client: httpx.Client, source: str, as_of: datetime) -> list[dict]:
    """Every visible row of one Source at `as_of`, paged. Columns are read by name because the
    server reports a column that is constant across a page under `constants` instead."""
    rows, cursor = [], None
    while True:
        body = {"context": {"as_of": as_of.isoformat()}, "source": source, "limit": 200}
        if cursor:
            body["cursor"] = cursor
        reply = client.post(API_URL, json=body, headers={"X-API-Key": API_KEY}).json()
        constants = reply.get("constants", {})
        rows += [{**constants, **dict(zip(reply["columns"], row))} for row in reply["rows"]]
        cursor = reply.get("cursor")
        if not cursor or len(rows) >= reply["total"]:
            return rows


def questions_for(source: str, config: dict, rows: list[dict]) -> tuple[list[dict], dict[str, str]]:
    """One Question per (series, origin) with enough history. Returns the Questions and, per
    series that produced none, the reason, so the run can report what it skipped."""
    field = config["series_field"]
    by_series: dict[str, dict[str, dict]] = {}
    for row in rows:
        # A Record of kind 'missing' is an empty cell at the provider. It is never carried
        # forward and never read as zero, so it cannot anchor or resolve a forecast.
        if row.get("kind") != "value" or row.get("value") is None:
            continue
        by_series.setdefault(row[field], {})[row["rate_date"]] = row

    questions, skipped = [], {}
    for series, observations in sorted(by_series.items()):
        days = sorted(observations)
        made = 0
        for index, origin in enumerate(days):
            history = index + 1
            if history < config["min_history"]:
                continue
            horizons = [h for h in config["horizons"] if index + h < len(days)]
            if not horizons:
                continue
            targets = [{
                "label": f"{h} business day{'s' if h > 1 else ''} after {origin}",
                "locate": {"rate_date": days[index + h]},
                "resolves_by": observations[days[index + h]]["visible"],
            } for h in horizons]
            opens_at = observations[origin]["visible"]
            horizon_text = ", ".join(str(h) for h in horizons)
            questions.append({
                "id": f"{source}.{slug(series)}.{origin}",
                "type": "quant",
                "domain": config["domain"],
                # Placeholder: the team should set the real class from the question taxonomy.
                "class": "1",
                "title": (f"What will {config['describe'](series)} be {horizon_text} business "
                          f"day(s) after {origin}?"),
                "background": (f"Forecast made at the end of {origin}, after that day's value "
                               f"became public. Only values visible at that moment may be used."),
                "resolution_criteria": config["criteria"].format(series=series),
                "opens_at": opens_at,
                "prediction_times": [opens_at],
                "resolves_by": targets[-1]["resolves_by"],
                "answer": {"kind": "quantiles", "unit": observations[origin]["unit"], "levels": LEVELS},
                "targets": targets,
                "authority": {"source": source, "locate": {field: series},
                              "value": "value", "version": "first"},
                "if_unresolved": "N/A if the Source publishes no value for a target rate date.",
                # Pilot metadata. Keys outside the format's own are preserved as `extra` and
                # ignored by the checks; the pilot reads the horizons to scale its spread.
                "pilot": {"origin": origin, "horizons": horizons, "history": history},
            })
            made += 1
        if not made:
            skipped[series] = f"{len(days)} observation(s), too few for a {config['min_history']}-day history plus a target"
    return questions, skipped


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="pilot_questions.jsonl")
    args = parser.parse_args()

    lines, report = [], []
    with httpx.Client(timeout=60) as client:
        for source, config in SOURCES.items():
            rows = read_source(client, source, config["catalogue_as_of"])
            questions, skipped = questions_for(source, config, rows)
            lines += questions
            report.append((source, len(questions), skipped))

    with open(args.out, "w") as handle:
        handle.writelines(json.dumps(question) + "\n" for question in lines)

    print(f"{len(lines)} questions written to {args.out}\n")
    for source, count, skipped in report:
        print(f"{source}: {count} questions")
        for series, reason in skipped.items():
            print(f"    no questions for {series}: {reason}")


if __name__ == "__main__":
    main()