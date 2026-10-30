"""TSA checkpoint throughput (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The traveler count and the checkpoint day."""
    payload = record.payload
    if payload.get("date") is None or payload.get("travelers") is None:
        return None
    return f"{payload['travelers']} travelers on {payload['date']}"


SPEC = SourceSpec(
    source_id="tsa-throughput",
    adapter="TsaThroughputAdapter",
    catalog={
        "name": "TSA checkpoint throughput",
        "topics": ["TSA", "airports", "travel", "throughput"],
        "purpose": "TSA's daily traveler count, as of the latest snapshot visible. until shows "
                   "the value an earlier snapshot held. since is the capture this version came "
                   "from. first_captured marks the earliest captured value of that day.",
        "fields": {
            "date": field("string", "Checkpoint day in America/New_York (YYYY-MM-DD)", fmt="date"),
            "travelers": field("integer", "Traveler throughput printed for that day"),
            "first_captured": field("boolean", "True on the earliest captured value of the day"),
            "since": field("datetime", "Wayback capture whose value this version holds"),
        },
        "time_semantics": "A version opens at the Wayback capture that first holds that value. "
                          "There is no weekday estimate and no end-of-day gate. A prior-year "
                          "column is the printed day minus 364 days per column, and it opens "
                          "when that page was captured.",
        "versions": "replace",
        "version_fields": ["since"],
        "form": "table",
        "table": {
            "columns": [("date", "date"), ("travelers", "travelers"),
                        ("first captured", "first_captured"), ("since", "since")],
            "constants": [],
            "order": ["date", "since"],
        },
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="date"),
)
