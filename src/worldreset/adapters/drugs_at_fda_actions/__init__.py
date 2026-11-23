"""Drugs @ FDA- Applications & Submissions (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field  # noqa: F401  (for fields)
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """A short label naming the item and, when known, its content period, form and version, e.g.
    "r/worldnews submission 1vonwpc: <title>". Returning None uses the shape's title_field or the
    Record's logical key. Indexes are rebuilt when this function, or any worldreset code it
    reaches, changes."""
    return None


SPEC = SourceSpec(
    source_id="drugs-at-fda-actions",
    adapter="DrugsAtFdaActionsAdapter",
    # What the research Tools tell agents about this Source; keys in adapters/spec.py.
    catalog={
        "name": "Drugs @ FDA- Applications & Submissions",
        "topics": [],
        "purpose": "What an agent finds here, in one sentence.",
        "fields": {},
        "time_semantics": "When a Record becomes visible, in one sentence.",
        "versions": None,
        # "table" when the sheet's "Index & retrieval" names a table or price lookup, else
        # "documents" (README, Adding a Source).
        "form": "documents",
    },
    title=title,
    # How the payloads read as text (adapters/spec.py lists the handlers): "html",
    # "wikitext", "text" or "section" reading body_field, or "values" (no body) for a table-form
    # Source; url_fields say where the public URL is ("provenance.url" is the capture's URL);
    # title_field names the document's own title (a headline), if it has one.
    shape=PayloadShape("text", body_field="text", url_fields=("provenance.url",)),
    # retriever="exact-bm25" is the default; worldreset/research/retrieval/ lists the others.
)
