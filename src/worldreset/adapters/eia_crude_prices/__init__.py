"""EIA WTI spot and NYMEX CL futures prices (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"RWTC (Cushing, OK WTI Spot Price FOB ...) 2024-04-01"; None without series, name or day."""
    p = record.payload
    if not p.get("series") or not p.get("name") or not p.get("trade_date"):
        return None
    return f"{p['series']} ({p['name']}) {p['trade_date']}"


SPEC = SourceSpec(
    source_id="eia-crude-prices",
    adapter="EiaCrudePricesAdapter",
    catalog={
        "name": "EIA WTI spot and NYMEX CL futures prices",
        "topics": ["crude oil", "oil prices", "wti", "futures", "energy", "eia"],
        "purpose": "Daily WTI Cushing spot prices (RWTC) and NYMEX light sweet crude futures "
                   "contracts 1-4 (RCLC1-RCLC4, to 2024-04-05) in dollars per barrel, as EIA "
                   "publishes them.",
        "fields": {
            "series": field("string", "EIA series id: RWTC, RCLC1, RCLC2, RCLC3 or RCLC4", fmt="upper"),
            "trade_date": field("string", "Trading day YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "A day's price is visible at the end (New York) of the first weekly "
                          "petroleum release day at least two days after it.",
        "versions": None, "form": "table",
        # EIA republishes these prices days later, so they are a statistic here; the live
        # futures bars are the markets vertical's.
        "vertical": "statistics",
        "naming": {"key": ["series"], "label": "{name}"},
        "table": {"columns": [("trade_date", "trade_date"), ("series", "series"),
                              ("value", "value"), ("release_day", "release_day"), ("flag", "flag")],
                  "constants": ["unit"], "order": ["trade_date", "series"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
