"""TSA checkpoint throughput (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The traveler count and the checkpoint day."""
    payload = record.payload
    if "travelers" not in payload:      # the research Tools also pass sparse payloads
        return None
    return f"{payload['travelers']} travelers on {payload['date']}"


SPEC = SourceSpec(
    source_id="tsa-throughput",
    adapter="TsaThroughputAdapter",
    catalog={
        "name": "TSA checkpoint throughput",
        "topics": ["TSA", "airports", "travel", "throughput"],
        "purpose": "TSA's daily count of travelers screened at its checkpoints, as of the latest "
                   "Wayback capture visible. since is the capture this value comes from; until "
                   "shows the value an earlier capture held. first_captured marks the earliest "
                   "captured value of the day, which is not always TSA's first print.",
        "fields": {
            "date": field("string", "Checkpoint day in America/New_York (YYYY-MM-DD)", fmt="date"),
            "travelers": field("integer", "Travelers screened that day, as printed"),
            "first_captured": field("boolean", "True on the earliest captured value of the day"),
            "since": field("datetime", "Wayback capture whose page printed this value"),
        },
        "time_semantics": "A value opens at the first Wayback capture of TSA's page or year page "
                          "that prints it for that day; there is no weekday estimate and no "
                          "end-of-day gate.",
        "versions": "replace",
        "version_fields": ["since"],
        "form": "table",
        "vertical": "statistics",
        # Every row is one measure, TSA's count for a day: one card, under the words of TSA's page.
        "naming": {"key": ["payload_kind"],
                   "label": "TSA checkpoint travel numbers, travelers screened per day "
                            "(throughput)"},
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
