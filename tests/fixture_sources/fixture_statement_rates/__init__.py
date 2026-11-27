"""Fixture Source (tests only): policy statements and the rate decisions they announce.

One documents-form Source with two payload kinds: each meeting's ``statement`` (plain text) and
its ``rate_decision`` (a row: the target range). ``table_kinds`` makes the decisions a table: a
default search finds the statements only, and a search naming the Source with
``payload_kind="rate_decision"`` lists the decisions. It has a small Adapter and ``sample.py``:
the example for Sources that publish documents and the numbers in them together. See
``tests/fixture_sources``.
"""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    if record.payload_kind == "rate_decision":
        return f"Rate decision of {p.get('meeting')}: target range {p.get('lower')}-{p.get('upper')}%"
    return f"Policy statement of {p.get('meeting')}"


SPEC = SourceSpec(
    source_id="fixture-statement-rates",
    adapter="FixtureStatementRatesAdapter",
    catalog={
        "name": "Fixture policy statements and rate decisions (tests only)",
        "topics": ["fixture", "central bank", "interest rate", "statement"],
        "purpose": "Each meeting's policy statement, and its rate decision as a table row.",
        "fields": {"meeting": field("string", "Meeting date YYYY-MM-DD", fmt="date")},
        "time_semantics": "A statement and its decision are visible at the statement's release.",
        "versions": None, "form": "documents",
        "vertical": "documents", "vertical_of": {"rate_decision": "statistics"},
        "table_kinds": ["rate_decision"], "table_link": "meeting",
        # Every decision is one measure: its rows are one group, named by their kind.
        "naming": {"key": ["payload_kind"], "label": "Policy rate target range"},
        "table": {"columns": [("meeting", "meeting"), ("lower %", "lower"), ("upper %", "upper")],
                  "constants": [], "order": ["meeting"]},
    },
    title=title,
    shape=PayloadShape("text", body_field="text", url_fields=("provenance.url",)),
)
