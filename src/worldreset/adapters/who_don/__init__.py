"""WHO Disease Outbreak News listing (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """A short label: the notice's own title and its UrlName, e.g.
    "Ebola virus disease - Democratic Republic of the Congo (2019-DON166)"."""
    p = record.payload
    return f"{p.get('title')} ({p.get('url_name')})"


SPEC = SourceSpec(
    source_id="who-don",
    adapter="WhoDonAdapter",
    # What the research Tools tell agents about this Source; keys in adapters/spec.py.
    catalog={
        "name": "WHO Disease Outbreak News listing",
        "topics": ["WHO", "disease outbreak", "public health", "emergency committee", "PHEIC"],
        "purpose": "WHO's Disease Outbreak News notices and IHR Emergency Committee / PHEIC "
                   "items (title, date, WHO link only; the full text is not in this Source).",
        "fields": {
            "url_name": field("string", "WHO's UrlName for the item, exactly as WHO prints it "
                              "(the Record's key)"),
            "don_id": field("string", "WHO's DonId, exactly as WHO prints it (not unique: "
                            "some ids name several items)"),
            "title": field("string", "Title as the WHO page shows it", match="contains"),
            "item_type": field("string", "disease-outbreak-news, emergency-committee or speech"),
            "published": field("string", "WHO display date (YYYY-MM-DD, UTC)", fmt="date"),
        },
        "time_semantics": "A notice is visible from the end of its WHO display date (UTC); "
                          "back-dated or re-created items open later, from the first capture "
                          "or creation time that shows them.",
        "versions": None,
        # "table" when the sheet's "Index & retrieval" names a table or price lookup, else
        # "documents" (README, Adding a Source).
        "form": "table",
        "table": {
            "columns": [("date", "published"), ("type", "item_type"), ("title", "title"),
                        ("UrlName", "url_name"), ("DonId", "don_id"), ("WHO link", "who_url")],
            "constants": [],
            "order": ["published", "url_name"],
        },
    },
    title=title,
    # A table-form Source has the "values" shape: no body, every payload field is a value;
    # url_fields say where the public URL is (the notice page first; "provenance.url" is the
    # capture's URL).
    shape=PayloadShape("values", url_fields=("who_url", "provenance.url")),
    # retriever="exact-bm25" is the default; worldreset/research/retrieval/ lists the others.
)