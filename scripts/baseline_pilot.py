"""Baseline pilot: score two naive forecasters on a WorldReset question set.

Establishes a floor score that any future forecasting agent must beat. No agent, no LLM, no
research step: two deliberately simple forecasters, scored with a proper scoring rule.

The pilot reads a question file in WorldReset's own format (see generate_pilot_questions.py) and,
for each Question, fetches the visible history at its Prediction time and resolves each target
from its Outcome authority. Every read goes through the HTTP API at an explicit As-of time, so
the server, not this code, enforces the visibility rule.

    export WORLDRESET_DATA_ROOT=/tmp/mini-world WORLDRESET_API_KEY=dev-key
    uv run python -m worldreset.api                                   # terminal 1
    python generate_pilot_questions.py --out pilot_questions.jsonl    # terminal 2
    python baseline_pilot.py pilot_questions.jsonl --out losses.csv
"""
from __future__ import annotations

import argparse
import csv
import os
import statistics
from collections import defaultdict
from datetime import datetime
from itertools import pairwise
from pathlib import Path

import httpx

from worldreset.adapters.registry import source_ids
from worldreset.questions import check_questions
from worldreset.questions.model import Question

API_URL = os.environ.get("WORLDRESET_API_URL", "http://127.0.0.1:18780") + "/v0/search"
API_KEY = os.environ.get("WORLDRESET_API_KEY", "dev-key")


class Environment:
    """Time-gated reads, with resolutions cached because many Questions share a target date."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self._resolved: dict[tuple, float | None] = {}
        self.reads = 0

    def search(self, source: str, as_of: datetime, filters: dict) -> list[dict]:
        rows, cursor = [], None
        while True:
            body = {"context": {"as_of": as_of.isoformat()}, "source": source,
                    "filters": filters, "limit": 200}
            if cursor:
                body["cursor"] = cursor
            reply = self.client.post(API_URL, json=body, headers={"X-API-Key": API_KEY}).json()
            self.reads += 1
            constants = reply.get("constants", {})
            rows += [{**constants, **dict(zip(reply["columns"], row))} for row in reply["rows"]]
            cursor = reply.get("cursor")
            if not cursor or len(rows) >= reply["total"]:
                return rows

    def history(self, question: Question) -> dict[str, float]:
        """rate_date -> value for the Question's series, as visible at its last Prediction time.
        Rows of kind 'missing' are empty cells at the provider: skipped, never carried forward."""
        rows = self.search(question.authority.source, question.prediction_times[-1],
                           dict(question.authority.locate))
        return {row["rate_date"]: float(row["value"]) for row in rows
                if row.get("kind") == "value" and row.get("value") is not None}

    def resolve(self, question: Question, target) -> float | None:
        """The realised value of one target, read at its own scheduled resolution time. Returns
        None if the authority published no value, in which case the target scores nothing."""
        filters = {**question.authority.locate, **target.locate}
        key = (question.authority.source, tuple(sorted(filters.items())), target.resolves_by)
        if key not in self._resolved:
            rows = self.search(question.authority.source, target.resolves_by, filters)
            usable = [r for r in rows if r.get("kind") == "value" and r.get("value") is not None]
            # Both Sources declare no vintages, so the latest visible version is the first print.
            # More than one row here would mean a vintaged Source, where 'first' needs an
            # explicit earliest-available_at read rather than the default latest-visible.
            assert len(usable) <= 1, f"{filters} returned {len(usable)} versions; handle vintages"
            self._resolved[key] = float(usable[0][question.authority.value]) if usable else None
        return self._resolved[key]


# --------------------------------------------------------------------- forecasters and score

def random_walk(history: list[float], horizon: int, levels) -> dict[float, float]:
    """Centre on the most recent value; widen with the volatility of past daily changes, scaled
    by sqrt(horizon) because variance accumulates roughly linearly over h steps."""
    changes = [b - a for a, b in pairwise(history)]
    sigma = statistics.stdev(changes)
    z = statistics.NormalDist()
    return {q: history[-1] + z.inv_cdf(q) * sigma * horizon ** 0.5 for q in levels}


def climatology(history: list[float], levels) -> dict[float, float]:
    """Ignore recency: the empirical quantiles of every value seen so far (expanding window).
    Independent of the horizon, so it forecasts the same distribution at every target."""
    cuts = statistics.quantiles(history, n=100, method="inclusive")
    return {q: cuts[round(q * 100) - 1] for q in levels}


def pinball(outcome: float, forecast: dict[float, float]) -> float:
    """Mean pinball (quantile) loss. For level q the loss is q*(y-f) when the outcome is at or
    above the forecast and (1-q)*(f-y) otherwise. The asymmetry is what makes it proper: it is
    minimised by the true quantile, so it rewards honest uncertainty over a confident guess."""
    return sum(q * (outcome - f) if outcome >= f else (1 - q) * (f - outcome)
               for q, f in forecast.items()) / len(forecast)


def covers(outcome: float, forecast: dict[float, float], lower: float, upper: float) -> bool:
    """Whether the outcome fell inside a central interval. Averaged over many forecasts this
    gives interval coverage, which the environment's Score definition names alongside pinball
    loss for quant Questions. Loss and coverage answer different questions: a forecaster can
    score well on average while being systematically over- or under-confident."""
    return forecast[lower] <= outcome <= forecast[upper]


# ----------------------------------------------------------------------------------- the run

def run(questions: list[Question], env: Environment) -> tuple[list[dict], int, int]:
    rows, gate_checks, unresolved = [], 0, 0
    for question in questions:
        pilot = question.extra["pilot"]
        seen = env.history(question)
        # Gate check: at the Prediction time, nothing later than the origin day may be visible.
        assert max(seen) == pilot["origin"], (
            f"leak: {question.id} saw {max(seen)} at its Prediction time")
        gate_checks += 1
        history = [seen[day] for day in sorted(seen)]
        levels = question.answer.levels
        walk_cache: dict[int, dict[float, float]] = {}
        climate = climatology(history, levels)
        for target, horizon in zip(question.targets, pilot["horizons"]):
            outcome = env.resolve(question, target)
            if outcome is None:
                unresolved += 1
                continue
            if horizon not in walk_cache:
                walk_cache[horizon] = random_walk(history, horizon, levels)
            walk_loss = pinball(outcome, walk_cache[horizon])
            climate_loss = pinball(outcome, climate)
            # Raw losses carry the series' own unit, so they cannot be averaged across series of
            # different scale (EUR/IDR is ~15,700 while EUR/GBP is ~0.82). Dividing by the level
            # known at the forecast origin gives a scale-free loss, in percent of the level.
            scale = history[-1]
            rows.append({
                "question_id": question.id,
                "source": question.authority.source,
                "series": next(iter(question.authority.locate.values())),
                "origin": pilot["origin"],
                "horizon": horizon,
                "target": next(iter(target.locate.values())),
                "outcome": outcome,
                "scale": scale,
                "history": pilot["history"],
                "random_walk": walk_loss,
                "climatology": climate_loss,
                "random_walk_rel": 100 * walk_loss / scale,
                "climatology_rel": 100 * climate_loss / scale,
                "rw_in_90": int(covers(outcome, walk_cache[horizon], 0.05, 0.95)),
                "rw_in_50": int(covers(outcome, walk_cache[horizon], 0.25, 0.75)),
                "clim_in_90": int(covers(outcome, climate, 0.05, 0.95)),
                "clim_in_50": int(covers(outcome, climate, 0.25, 0.75)),
            })
    return rows, gate_checks, unresolved


def summarise(subset: list[dict]) -> tuple[float, float, int]:
    walk = statistics.mean(r["random_walk"] for r in subset)
    climate = statistics.mean(r["climatology"] for r in subset)
    wins = sum(1 for r in subset if r["random_walk"] < r["climatology"])
    return walk, climate, wins


def share(subset: list[dict], key: str) -> float:
    """The percentage of forecasts in `subset` whose flag `key` is set."""
    return 100 * sum(r[key] for r in subset) / len(subset)


def report(rows: list[dict], gate_checks: int, unresolved: int, reads: int) -> None:

    print(f"{len(rows)} scored forecasts from {gate_checks} Questions · {reads} gated reads · "
          f"{gate_checks} gate checks passed, 0 leaks · {unresolved} target(s) unresolved\n")

    by_source = defaultdict(list)
    for row in rows:
        by_source[row["source"]].append(row)

    for source, subset in by_source.items():
        print(f"{source}: mean pinball loss by horizon. 'raw' is in the series' own unit; "
              f"'rel' is percent of the level at the origin.")
        print(f"{'horizon':>8} {'n':>5} {'RW raw':>9} {'clim raw':>9} "
              f"{'RW rel':>9} {'clim rel':>9} {'RW wins':>10}")
        for horizon in sorted({r["horizon"] for r in subset}):
            at_h = [r for r in subset if r["horizon"] == horizon]
            walk, climate, wins = summarise(at_h)
            print(f"{horizon:>6}d {len(at_h):>5} {walk:>9.4f} {climate:>9.4f} "
                  f"{statistics.mean(r['random_walk_rel'] for r in at_h):>9.4f} "
                  f"{statistics.mean(r['climatology_rel'] for r in at_h):>9.4f} "
                  f"{f'{wins}/{len(at_h)}':>10}")
        # The win rate compares the two losses within one forecast, so dividing both by the same
        # scale cannot change it: it is the one headline that is scale-free by construction.
        print(f"{'median':>8} {len(subset):>5} "
              f"{statistics.median(r['random_walk'] for r in subset):>9.4f} "
              f"{statistics.median(r['climatology'] for r in subset):>9.4f} "
              f"{statistics.median(r['random_walk_rel'] for r in subset):>9.4f} "
              f"{statistics.median(r['climatology_rel'] for r in subset):>9.4f}\n")

    print("Interval coverage: how often the outcome fell inside the stated interval. A "
          "well-calibrated forecaster hits 90% and 50%; below means over-confident.")
    print(f"{'source':>15} {'horizon':>8} {'n':>5} {'RW 90%':>8} {'clim 90%':>9} "
          f"{'RW 50%':>8} {'clim 50%':>9}")
    for source, subset in by_source.items():
        for horizon in sorted({r["horizon"] for r in subset}):
            at_h = [r for r in subset if r["horizon"] == horizon]
            print(f"{source:>15} {horizon:>6}d {len(at_h):>5} "
                  f"{share(at_h, 'rw_in_90'):>7.1f}% {share(at_h, 'clim_in_90'):>8.1f}% "
                  f"{share(at_h, 'rw_in_50'):>7.1f}% {share(at_h, 'clim_in_50'):>8.1f}%")
    print()

    print("treasury-rates: mean pinball loss by tenor, in percentage points of yield "
          "(one unit throughout, so raw losses are comparable here)")
    print(f"{'tenor':>8} {'n':>5} {'random walk':>13} {'climatology':>13}")
    treasury = by_source.get("treasury-rates", [])
    for series in sorted({r["series"] for r in treasury},
                         key=lambda t: (t.split()[1], float(t.split()[0]))):
        at_s = [r for r in treasury if r["series"] == series]
        walk, climate, _ = summarise(at_s)
        print(f"{series:>8} {len(at_s):>5} {walk:>13.4f} {climate:>13.4f}")

    fx = by_source.get("ecb-fx", [])
    if fx:
        print("\necb-fx: the five currencies where the random walk helps least, "
              "as percent of the series level")
        ranked = sorted({r["series"] for r in fx},
                        key=lambda s: -statistics.mean(r["random_walk_rel"] for r in fx
                                                       if r["series"] == s))
        print(f"{'currency':>9} {'n':>5} {'random walk':>13} {'climatology':>13}")
        for series in ranked[:5]:
            at_s = [r for r in fx if r["series"] == series]
            print(f"{series:>9} {len(at_s):>5} "
                  f"{statistics.mean(r['random_walk_rel'] for r in at_s):>13.4f} "
                  f"{statistics.mean(r['climatology_rel'] for r in at_s):>13.4f}")
        pegged = [s for s in ranked
                  if statistics.mean(r["random_walk_rel"] for r in fx if r["series"] == s) == 0]
        if pegged:
            print(f"  zero loss (rate did not move in the window): {', '.join(sorted(pegged))}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("questions", type=Path, help="a WorldReset question file (JSON lines)")
    parser.add_argument("--out", help="write per-forecast losses to this CSV")
    args = parser.parse_args()

    questions, problems = check_questions(args.questions.read_text().splitlines(),
                                          sources=source_ids())
    errors = [p for p in problems if p.severity == "error"]
    if errors:
        raise SystemExit("\n".join(str(p) for p in errors))
    print(f"{len(questions)} questions read from {args.questions}, no errors\n")

    with httpx.Client(timeout=60) as client:
        env = Environment(client)
        rows, gate_checks, unresolved = run(questions, env)
    report(rows, gate_checks, unresolved, env.reads)

    if args.out:
        with open(args.out, "w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(f"\nper-forecast losses written to {args.out}")


if __name__ == "__main__":
    main()