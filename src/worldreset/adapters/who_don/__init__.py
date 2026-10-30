"""WHO Disease Outbreak News, Emergency Committee items and DG speeches (see README.md)."""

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
        "name": "WHO Disease Outbreak News and PHEIC items",
        "topics": ["WHO", "disease outbreak", "public health", "emergency committee", "PHEIC"],
        "purpose": "WHO's Disease Outbreak News notices, IHR Emergency Committee and PHEIC "
                   "announcements, and the Director-General speeches named with them "
                   "(title, date and WHO link only; the full text is not in this Source).",
        "fields": {
            "url_name": field("string", "WHO's UrlName for the item, exactly as WHO prints it "
                              "(the Record's key)"),
            "don_id": field("string", "WHO's DonId, exactly as WHO prints it, or null when the "
                            "route has none (not unique: some ids name several items)"),
            "title": field("string", "The heading the page shows: OverrideTitle when WHO set "
                            "one, otherwise Title, plus TitleSuffix when that is set",
                            match="contains"),
            "item_type": field("string", "disease-outbreak-news, emergency-committee or speech"),
            "published": field("string", "WHO display date (YYYY-MM-DD, UTC)", fmt="date"),
        },
        "time_semantics": "An item is visible from the end of its WHO display day (UTC). A "
                          "Disease Outbreak News item created 1–7 days later opens at the earlier "
                          "of DateCreated and the first capture, and not before that day ends. "
                          "One re-created on or after 2021-06-01 stays on the display day when a "
                          "capture falls on that day or the next; otherwise it opens at the "
                          "earlier of DateCreated and the first capture. A notice displayed "
                          "before June 2021 with a longer creation lag stays on the display day. "
                          "News and speeches ignore DateCreated. A named PHEIC start or end "
                          "whose first capture is later than the next day opens at that capture.",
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