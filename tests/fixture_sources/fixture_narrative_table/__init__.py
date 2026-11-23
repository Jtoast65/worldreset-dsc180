"""Fixture Source (tests only): report editions with one narrative section and a native table.

One Record per report edition and version. Its text is one headed section (the ``section``
handler reads ``{"heading": ..., "text": ...}``) and its native table (``table_field``) is shown
as values, its first cells on the search card. A corrected version replaces the original. No
test runs an Adapter for it, so it has no ``adapter.py``. See ``tests/fixture_sources``.
"""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    return f"Report {p.get('edition')} ({p.get('version')}), released {p.get('release_date')}"


SPEC = SourceSpec(
    source_id="fixture-narrative-table",
    adapter="FixtureNarrativeTableAdapter",
    catalog={
        "name": "Fixture report editions (tests only)",
        "topics": ["fixture", "report", "narrative", "balance sheet"],
        "purpose": "Monthly report editions: one narrative section and its balance-sheet values.",
        "fields": {"edition": field("string", "Report edition YYYY-MM", fmt="month"),
                   "version": field("string", "original or v2 (corrected)", fmt="lower"),
                   "release_date": field("string", "Nominal release date", fmt="date")},
        "time_semantics": "Originals at their release time; a correction from its earliest public copy.",
        "versions": "replace", "version_fields": ["version"], "form": "documents",
        "vertical": "documents",
    },
    title=title,
    # The narrative section is the text; the native table is shown as values.
    shape=PayloadShape("section", body_field="narrative_section", table_field="table",
                       url_fields=("provenance.pdf_url",)),
)
