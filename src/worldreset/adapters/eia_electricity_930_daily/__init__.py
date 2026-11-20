"""EIA-930 daily electricity demand (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"EIA-930 US48 daily demand 2025-03-09"."""
    p = record.payload
    if not p.get("respondent") or not p.get("local_date"):
        return None
    return f"EIA-930 {p['respondent']} daily demand {p['local_date']}"


SPEC = SourceSpec(
    source_id="eia-electricity-930-daily",
    adapter="EiaElectricity930DailyAdapter",
    catalog={
        "name": "EIA-930 daily electricity demand",
        "topics": ["electricity", "power demand", "grid", "load", "eia", "balancing authorities"],
        "purpose": "Daily electricity demand (MWh) of each U.S. balancing authority, region and "
                   "the Lower 48 as EIA's Hourly Electric Grid Monitor publishes it, with the "
                   "day's peak hourly demand (MW) and its hour.",
        "fields": {
            "respondent": field("string", "Balancing authority (CISO), region (CAL) or US48", fmt="upper"),
            "local_date": field("string", "The respondent's local day, YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "Each local day is visible the next day at 10:00 New York (two days "
                          "later through 2018-02-04 for ten authorities EIA withheld); values are "
                          "today's revised ones, not the first print.",
        "versions": None, "form": "table",
        # One card per balancing authority, region or US48.
        "vertical": "statistics",
        "naming": {"key": ["respondent"], "label": "{respondent} daily electricity demand"},
        "table": {"columns": [("date", "local_date"), ("respondent", "respondent"),
                              ("demand_mwh", "demand_mwh"), ("peak_mw", "peak_mw"),
                              ("peak_hour_utc", "peak_hour_ending_utc"),
                              ("imputed_hours", "imputed_hours"), ("adjusted_hours", "adjusted_hours")],
                  "constants": ["time_zone", "flag"], "order": ["local_date", "respondent"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
