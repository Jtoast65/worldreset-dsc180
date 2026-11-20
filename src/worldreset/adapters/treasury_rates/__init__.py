"""Treasury daily par yield curve (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"Treasury 10 Yr par yield 2018-10-16"; None for a payload without tenor or date."""
    p = record.payload
    if not p.get("tenor") or not p.get("rate_date"):
        return None
    return f"Treasury {p['tenor']} par yield {p['rate_date']}"


SPEC = SourceSpec(
    source_id="treasury-rates",
    adapter="TreasuryRatesAdapter",
    catalog={
        "name": "Treasury daily par yield curve",
        "topics": ["interest rates", "treasury yields", "yield curve", "bonds", "finance"],
        "purpose": "U.S. Treasury daily par yield curve rates by tenor (1 Mo to 30 Yr), in percent, "
                   "as Treasury prints them; an empty cell is a missing value, never 0.",
        "fields": {
            "tenor": field("string", "Tenor as Treasury labels it, e.g. 1 Mo, 2 Yr, 10 Yr, 1.5 Month"),
            "rate_date": field("string", "Rate date YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "Each rate is visible at 18:00 New York time on its rate date.",
        "versions": None, "form": "table",
        # One card per tenor: its last row in table order is the latest rate date.
        "vertical": "statistics",
        "naming": {"key": ["tenor"], "label": "US Treasury {tenor} par yield"},
        "table": {"columns": [("rate_date", "rate_date"), ("tenor", "tenor"), ("value", "value"),
                              ("kind", "kind")],
                  "constants": ["unit"], "order": ["rate_date", "tenor"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
