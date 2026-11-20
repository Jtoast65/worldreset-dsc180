"""ECB Survey of Professional Forecasters: the consensus of each round (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record

NAMES = {"HICP": "HICP inflation", "CORE": "core inflation", "RGDP": "real GDP growth",
         "UNEM": "unemployment rate"}


def title(record: Record) -> str | None:
    """"ECB SPF 2024Q4 HICP inflation forecast for 2025 (calendar year)". The Adapter writes every
    field it reads; None only for a payload without them, which every Source's title must
    tolerate (tests/adapters/test_registry.py)."""
    p = record.payload
    if "round" not in p:
        return None
    return (f"ECB SPF {p['round'].replace(':', '')} {NAMES[p['topic']]} forecast "
            f"for {p['target_period']} ({p['horizon']})")


SPEC = SourceSpec(
    source_id="ecb-spf",
    adapter="EcbSpfAdapter",
    catalog={
        "name": "ECB Survey of Professional Forecasters (euro area consensus)",
        "topics": ["inflation", "HICP", "core inflation", "GDP growth", "real GDP", "growth",
                   "unemployment", "unemployment rate", "euro area", "eurozone", "ECB",
                   "survey", "professional forecasters", "consensus forecast",
                   "inflation expectations", "probability distribution"],
        "purpose": "The euro area consensus of each quarterly ECB Survey of Professional "
                   "Forecasters round: for HICP inflation, core inflation, real GDP growth and "
                   "the unemployment rate, per target year (or rolling month/quarter, or longer "
                   "term), the mean point forecast, its 25th-75th percentile spread, the number "
                   "of forecasters and the mean probability of each outcome range. Compare "
                   "rounds with a target_period filter to see how the consensus moved.",
        "fields": {
            "round": field("string", "Survey round, e.g. 2026:Q3 (2026Q3 also works)", fmt="quarter"),
            "topic": field("string", "Variable code: HICP (HICP inflation, all items, % y/y), "
                           "CORE (core HICP inflation excluding energy, food, alcohol and "
                           "tobacco, % y/y), RGDP (real GDP growth, % y/y), UNEM (unemployment "
                           "rate, % of labour force)", fmt="upper"),
            "target_period": field("string", "Target as the round labels it: a year (2026), a "
                                   "rolling month (2027Jun, inflation and unemployment) or "
                                   "quarter (2027Q1, GDP)"),
            "horizon": field("string", "calendar year, rolling or longer term (the year four "
                             "or five years ahead)", fmt="lower"),
        },
        "time_semantics": "Each round is visible at the end of its results-published day in "
                          "Frankfurt, as the ECB's SPF round calendar states. A value the ECB "
                          "added to or changed in its replies file after that day is visible from "
                          "the first Internet Archive capture of the file that shows it, and its "
                          "earlier value is not served.",
        "versions": None, "form": "table",
        "vertical": "forecasts",
        # One card per variable and target: its last row in table order is the latest round's
        # consensus for that target.
        "naming": {"key": ["topic", "target_period"],
                   "label": "Euro area {topic_label}, {target_period}: ECB Survey of Professional "
                            "Forecasters (SPF) forecast"},
        "table": {"columns": [("round", "round"), ("topic", "topic"),
                              ("target", "target_period"), ("horizon", "horizon"),
                              ("mean", "mean_point"), ("p25", "p25_point"),
                              ("p75", "p75_point"), ("forecasters", "n_point"),
                              ("probabilities", "buckets"),
                              ("with_distribution", "n_distribution")],
                  "constants": ["topic_label", "unit", "probability_unit", "aggregate"],
                  "order": ["topic", "target_period", "round"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
