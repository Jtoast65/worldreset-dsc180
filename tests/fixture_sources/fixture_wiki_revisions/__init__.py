"""Fixture Source (tests only): wiki page revisions in wikitext.

One Record per page revision. A later revision replaces an earlier one; a filter naming a
revision (``revision_id``, ``parent_id``) shows the revisions it names. Every filter is an
integer. No test runs an Adapter for it, so it has no ``adapter.py``. See ``tests/fixture_sources``.
"""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    return f"Wiki page {p.get('page_id')}, revision {p.get('revision_id')}"


SPEC = SourceSpec(
    source_id="fixture-wiki-revisions",
    adapter="FixtureWikiRevisionsAdapter",
    catalog={
        "name": "Fixture wiki revisions (tests only)", "topics": ["fixture", "wiki", "revision"],
        "purpose": "Page text as of each revision.",
        "fields": {"page_id": field("integer", "Native page identifier"),
                   "revision_id": field("integer", "Native revision identifier"),
                   "parent_id": field("integer", "Parent revision identifier")},
        "time_semantics": "A revision is visible from its edit time.",
        "versions": "replace", "version_fields": ["revision_id", "parent_id"], "form": "documents",
        "vertical": "reference",
    },
    title=title,
    shape=PayloadShape("wikitext", body_field="wikitext", url_fields=("attribution_url",)),
)
