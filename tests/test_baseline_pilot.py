"""Tests for the baseline pilot's forecasters, score and question generation.

No network: the forecasters and the score are pure functions, and question generation is
exercised on synthetic rows of the shape the API returns.

    uv run pytest tests/test_baseline_pilot.py -q
"""
from __future__ import annotations

import statistics
import sys
from pathlib import Path

import pytest

# The two scripts live in scripts/; add it to the path so they can be imported as modules.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from worldreset.questions import check_questions
from baseline_pilot import climatology, covers, pinball, random_walk
from generate_pilot_questions import questions_for, slug
LEVELS = [0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95]


# ------------------------------------------------------------------------------ pinball loss

def test_pinball_is_zero_for_a_forecast_that_lands_exactly_on_the_outcome():
    forecast = dict.fromkeys(LEVELS, 3.20)
    assert pinball(3.20, forecast) == 0.0


def test_pinball_matches_a_hand_computed_value():
    # Outcome above the 5% and 50% lines, below the 95% line.
    forecast = {0.05: 3.10, 0.50: 3.20, 0.95: 3.30}
    expected = (0.05 * (3.23 - 3.10) + 0.50 * (3.23 - 3.20) + 0.05 * (3.30 - 3.23)) / 3
    assert pinball(3.23, forecast) == pytest.approx(expected)


def test_pinball_penalises_a_high_quantile_more_for_being_too_low():
    """At the 95% level the outcome should rarely exceed the forecast, so overshooting the
    forecast must cost far more than undershooting it by the same amount."""
    too_low = pinball(3.30, {0.95: 3.20})     # outcome 0.10 above the line
    too_high = pinball(3.10, {0.95: 3.20})    # outcome 0.10 below the line
    assert too_low == pytest.approx(0.95 * 0.10)
    assert too_high == pytest.approx(0.05 * 0.10)
    assert too_low > too_high


def test_pinball_is_symmetric_at_the_median():
    assert pinball(3.30, {0.50: 3.20}) == pytest.approx(pinball(3.10, {0.50: 3.20}))


# -------------------------------------------------------------------------- interval coverage

@pytest.mark.parametrize(
    ("outcome", "expected"),
    [(3.20, True), (3.05, False), (3.35, False), (3.10, True), (3.30, True)],
)
def test_covers_includes_the_interval_endpoints(outcome, expected):
    forecast = {0.05: 3.10, 0.95: 3.30}
    assert covers(outcome, forecast, 0.05, 0.95) is expected


# ------------------------------------------------------------------------------- forecasters

def test_random_walk_quantiles_ascend_and_centre_on_the_latest_value():
    forecast = random_walk([3.00, 3.05, 3.10, 3.08, 3.20], 1, LEVELS)
    assert forecast[0.50] == pytest.approx(3.20)
    values = [forecast[q] for q in LEVELS]
    assert values == sorted(values)


def test_random_walk_spread_grows_with_the_square_root_of_the_horizon():
    history = [3.00, 3.05, 3.10, 3.08, 3.20]
    one = random_walk(history, 1, LEVELS)
    four = random_walk(history, 4, LEVELS)
    # Four steps should double the half-width of any interval, since sqrt(4) == 2.
    assert (four[0.95] - four[0.50]) == pytest.approx(2 * (one[0.95] - one[0.50]))


def test_random_walk_has_no_spread_when_the_series_has_not_moved():
    """A pegged series gives zero volatility, so every quantile collapses onto the peg."""
    forecast = random_walk([1.9558] * 5, 3, LEVELS)
    assert set(forecast.values()) == {1.9558}
    assert pinball(1.9558, forecast) == 0.0


def test_climatology_quantiles_ascend_and_ignore_the_horizon():
    history = [3.00, 3.05, 3.10, 3.08, 3.20]
    forecast = climatology(history, LEVELS)
    values = [forecast[q] for q in LEVELS]
    assert values == sorted(values)
    # It takes no horizon argument at all, so it cannot vary with one.
    assert forecast == climatology(history, LEVELS)


def test_climatology_median_is_the_median_of_the_history():
    history = [3.00, 3.05, 3.10, 3.08, 3.20]
    assert climatology(history, LEVELS)[0.50] == pytest.approx(statistics.median(history))


# ------------------------------------------------------------------------ question generation

def test_slug_makes_an_id_fragment_from_a_series_name():
    assert slug("10 Yr") == "10-yr"
    assert slug("1 Mo") == "1-mo"
    assert slug("USD") == "usd"


def row(series: str, date: str, value: float | None, kind: str = "value") -> dict:
    return {"tenor": series, "rate_date": date, "value": value, "kind": kind,
            "unit": "percent", "visible": f"{date}T22:00:00+00:00"}


CONFIG = {
    "series_field": "tenor",
    "domain": "Macro & monetary",
    "horizons": [1, 3],
    "min_history": 3,
    "describe": lambda series: f"the test {series} series",
    "criteria": "Resolves to the {series} value on the target date.",
}


def test_no_questions_until_the_minimum_history_is_met():
    """Mirrors the RUB case: a series that stops being quoted never has enough history plus a
    target, so it must yield no questions rather than a forecast made from almost nothing."""
    rows = [row("SHORT", f"2018-10-0{d}", 2.0 + d / 100) for d in (1, 2)]
    questions, skipped = questions_for("treasury-rates", CONFIG, rows)
    assert questions == []
    assert "SHORT" in skipped


def test_targets_are_the_requested_horizons_in_business_days():
    """Horizons count business days present in the series, not calendar days: the 3-day target
    of 2018-10-03 is 2018-10-08, because the 6th and 7th were a weekend."""
    dates = ["2018-10-01", "2018-10-02", "2018-10-03", "2018-10-04", "2018-10-05", "2018-10-08"]
    rows = [row("10 Yr", date, 3.0 + i / 100) for i, date in enumerate(dates)]
    questions, _ = questions_for("treasury-rates", CONFIG, rows)

    # min_history is 3, so the first three dates cannot be origins. The last date has no
    # target at either horizon, so it yields no question at all.
    assert [q["pilot"]["origin"] for q in questions] == ["2018-10-03", "2018-10-04", "2018-10-05"]

    first = questions[0]
    assert first["pilot"]["horizons"] == [1, 3]
    assert [t["locate"]["rate_date"] for t in first["targets"]] == ["2018-10-04", "2018-10-08"]


def test_an_origin_with_no_remaining_target_yields_no_question():
    """The final observations have nothing left to forecast, so they must be dropped rather
    than emitted as a Question with an empty target list, which the checker would reject."""
    dates = ["2018-10-01", "2018-10-02", "2018-10-03"]
    rows = [row("10 Yr", date, 3.0 + i / 100) for i, date in enumerate(dates)]
    questions, _ = questions_for("treasury-rates", CONFIG, rows)
    assert questions == []


def test_missing_rows_are_skipped_rather_than_carried_forward():
    """A 'missing' Record is an empty cell at the provider. It must not anchor a forecast."""
    dates = ["2018-10-01", "2018-10-02", "2018-10-03", "2018-10-04"]
    rows = [row("10 Yr", date, 3.0 + i / 100) for i, date in enumerate(dates)]
    rows.append(row("10 Yr", "2018-10-05", None, kind="missing"))
    questions, _ = questions_for("treasury-rates", CONFIG, rows)
    targets = {t["locate"]["rate_date"] for q in questions for t in q["targets"]}
    assert "2018-10-05" not in targets


def test_resolves_by_equals_the_last_target_and_follows_the_prediction_time():
    """Both are requirements of the question format: the checker rejects a Question whose
    resolves_by differs from its last target's, or whose resolution precedes a forecast."""
    dates = ["2018-10-01", "2018-10-02", "2018-10-03", "2018-10-04", "2018-10-05", "2018-10-08"]
    rows = [row("10 Yr", date, 3.0 + i / 100) for i, date in enumerate(dates)]
    questions, _ = questions_for("treasury-rates", CONFIG, rows)
    assert questions
    for question in questions:
        assert question["resolves_by"] == question["targets"][-1]["resolves_by"]
        assert question["resolves_by"] > question["prediction_times"][-1]


def test_generated_questions_pass_the_repository_checker():
    """The strongest guard: generated questions must satisfy the environment's own format
    checks, not merely the generator's expectations."""
    dates = [f"2018-10-{d:02d}" for d in (1, 2, 3, 4, 5, 8, 9, 10)]
    rows = [row("10 Yr", date, 3.0 + i / 100) for i, date in enumerate(dates)]
    questions, _ = questions_for("treasury-rates", CONFIG, rows)
    questions = [q for q in questions if q["targets"]]
    assert questions

    import json
    parsed, problems = check_questions([json.dumps(q) for q in questions],
                                       sources={"treasury-rates"})
    assert [p for p in problems if p.severity == "error"] == []
    assert len(parsed) == len(questions)