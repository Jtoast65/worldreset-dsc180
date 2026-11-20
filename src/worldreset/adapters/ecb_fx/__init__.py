"""ECB euro reference rates (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"ECB reference rate USD per EUR 2022-03-01"; None for a payload without currency or date."""
    p = record.payload
    if not p.get("currency") or not p.get("rate_date"):
        return None
    return f"ECB reference rate {p['currency']} per EUR {p['rate_date']}"


SPEC = SourceSpec(
    source_id="ecb-fx",
    adapter="EcbFxAdapter",
    catalog={
        "name": "ECB euro reference rates",
        "topics": ["exchange rates", "currencies", "euro", "foreign exchange", "finance"],
        "purpose": "The ECB's daily euro foreign exchange reference rates (units of each currency "
                   "per euro), as printed; a reference rate, not a market close. A suspended "
                   "currency's day is a missing value, never 0.",
        "fields": {
            "currency": field("string", "ISO 4217 code of the currency, e.g. USD", fmt="upper"),
            "rate_date": field("string", "Rate date YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "Each rate is visible at 16:00 Frankfurt time on its rate date.",
        "versions": None, "form": "table",
        # A reference rate the ECB sets once a day, not a traded price: statistics, not markets.
        "vertical": "statistics",
        "naming": {"key": ["currency"], "label": "ECB euro reference rate, {currency} per EUR"},
        "table": {"columns": [("rate_date", "rate_date"), ("currency", "currency"),
                              ("value", "value"), ("unit", "unit"), ("kind", "kind")],
                  "constants": ["label"], "order": ["rate_date", "currency"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
