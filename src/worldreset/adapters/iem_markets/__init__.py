"""Iowa Electronic Markets prices and prospectuses (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"IEM PRES20_WTA DEM20_WTA 2020-11-03: last 0.910 (low 0.850, high 0.925, 1,234 units)" for
    a price row; "IEM prospectus Congress26: <title>" for a prospectus."""
    p = record.payload
    if not p.get("market"):
        return None
    if record.payload_kind == "prospectus":
        return f"IEM prospectus {p['market']}: {p.get('title') or ''}".rstrip(": ")
    if not p.get("contract") or not p.get("trade_day"):
        return None
    last = p.get("last_printed") or "no price"
    if p.get("carried"):
        return f"IEM {p['market']} {p['contract']} {p['trade_day']}: last {last} (no trades, carried)"
    return (f"IEM {p['market']} {p['contract']} {p['trade_day']}: last {last} (low "
            f"{p.get('low_printed')}, high {p.get('high_printed')}, {p.get('units')} units)")


SPEC = SourceSpec(
    source_id="iem-markets",
    adapter="IemMarketsAdapter",
    catalog={
        "name": "Iowa Electronic Markets (IEM) prices and prospectuses",
        "topics": ["Iowa Electronic Markets", "IEM", "prediction market", "election odds",
                   "presidential election", "congressional control", "House control",
                   "Senate control", "vote share", "winner-takes-all", "Fed rate market",
                   "University of Iowa"],
        "purpose": "Each Iowa Electronic Markets market's prospectus (its contracts and how they "
                   "pay off) and its daily prices as printed: per contract and trade day the "
                   "units and dollar volume traded and the low, high and last price in dollars "
                   "of a contract paying $1, read as the market's probability of that outcome "
                   "(2017 on: presidential, congressional, convention and other markets).",
        "fields": {
            "market": field("string", "The IEM market name, e.g. PRES20_WTA, Congress26",
                            match="contains"),
            "contract": field("string", "The contract code, e.g. DEM20_WTA, RH_RS26",
                              match="contains"),
            "trade_day": field("string", "Trade day YYYY-MM-DD (Iowa City)", fmt="date"),
            "market_id": field("integer", "The IEM Market_ID, e.g. 384"),
        },
        "time_semantics": "A day's prices are visible at the end of that trade day in Iowa City "
                          "(America/Chicago); a prospectus at the first capture of it we hold "
                          "(the Archive's, else ours).",
        "versions": None,
        "form": "documents",
        "vertical": "documents",
        "vertical_of": {"daily_price": "forecasts"},
        "table_kinds": ["daily_price"],
        "table_link": "market",
        "naming": {"key": ["payload_kind", "market", "contract"],
                   "label": "{market} {contract}"},
        "table": {"columns": [("trade day", "trade_day"), ("contract", "contract"),
                              ("last $", "last"), ("low $", "low"), ("high $", "high"),
                              ("units", "units"), ("dollar volume", "dollar_volume"),
                              ("carried (no trades)", "carried")],
                  "constants": ["market", "unit"],
                  "order": ["market", "contract", "trade_day"]},
    },
    title=title,
    shape=PayloadShape("text", body_field="text", url_fields=("provenance.url",),
                       title_field="title"),
)
