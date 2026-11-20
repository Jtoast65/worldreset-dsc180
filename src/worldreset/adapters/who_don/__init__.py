"""WHO Disease Outbreak News, Emergency Committee items and DG speeches (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    """A short label: the item's own title and its UrlName, e.g.
    "Ebola virus disease - Democratic Republic of the Congo (2019-DON166)". The research Tools
    call it on sparse payloads too (tests/adapters/test_registry.py), hence ``get``."""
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
                              "(the Record's key, except for a news item, whose key is its page "
                              "path because WHO reuses a few news UrlNames)"),
            "don_id": field("string", "WHO's DonId of a Disease Outbreak News notice, exactly as "
                            "WHO prints it, or null (not unique: some ids name several items)"),
            "title": field("string", "The heading the page shows: OverrideTitle when WHO set "
                            "one, otherwise Title, plus TitleSuffix when that is set",
                            match="contains"),
            "item_type": field("string", "don (a Disease Outbreak News notice), "
                               "pheic_announcement (an item that declares or ends a public "
                               "health emergency of international concern) or ec_statement "
                               "(any other Emergency Committee item)"),
            "news_type": field("string", "WHO's NewsType of a news item (Statement, News "
                               "release, Transcript), Speech for a Director-General speech, null "
                               "for a notice"),
            "display_date": field("string", "The date WHO displays (YYYY-MM-DD, the UTC date of "
                                  "PublicationDateAndTime)", fmt="date"),
        },
        "time_semantics": "An item opens at the end of its UTC display day, or later where "
                          "WHO's creation time or the first Wayback capture shows it went up "
                          "later (a notice created 1–7 days late or re-created after June 2021, "
                          "a PHEIC start or end first captured after the next day).",
        "versions": None,
        # "table" when the sheet's "Index & retrieval" names a table or price lookup, else
        # "documents" (README, Adding a Source).
        "form": "table",
        # Dated notices and announcements without their text: event rows (records), not
        # documents, whose search reads text.
        "vertical": "records",
        # One card per heading: WHO repeats a disease and country heading for each update on an
        # outbreak ("Ebola virus disease – Democratic Republic of the Congo").
        "naming": {"key": ["title"], "label": "{title} (WHO outbreak news)"},
        "table": {
            "columns": [("date", "display_date"), ("type", "item_type"),
                        ("news type", "news_type"), ("title", "title"), ("UrlName", "url_name"),
                        ("DonId", "don_id"), ("WHO link", "who_url")],
            "constants": [],
            "order": ["display_date", "url_name"],
        },
    },
    title=title,
    # A table-form Source has the "values" shape: no body, every payload field is a value;
    # url_fields say where the public URL is (the notice page first; "provenance.url" is the
    # capture's URL).
    shape=PayloadShape("values", url_fields=("who_url", "provenance.url")),
    # retriever="exact-bm25" is the default; worldreset/research/retrieval/ lists the others.
)