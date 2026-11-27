"""Forecast news archive: dated CC-NEWS article captures (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    text = str(p.get("title") or "(untitled article)")
    if p.get("publisher"):
        text += f" — {p['publisher']}"
    if p.get("claimed_published_on"):
        text += f", dated {p['claimed_published_on']} by publisher"
    return text


SPEC = SourceSpec(
    source_id="forecast-news",
    adapter="ForecastNewsAdapter",
    retriever="news-hybrid",          # BM25 fused with dense vectors; it passed the news gates (README.md)
    catalog={
        "name": "Forecast news archive", "topics": ["news", "politics", "economy", "events"],
        "purpose": "Dated news articles; search topics, people, places and events.",
        "fields": {"publisher": field("string", "Article publisher (domain)", fmt="lower"),
                   "claimed_published_on": field("string", "Publisher's claimed date, not the gate",
                                                 fmt="date"),
                   "capture_day": field("string", "Archive capture day", fmt="date")},
        "time_semantics": "Visible at the end of its UTC capture day; the publisher's claimed date is in the title.",
        "versions": None, "form": "documents",
        "vertical": "news",
    },
    title=title,
    # The article body is plain text; dense chunks lead with its own headline.
    shape=PayloadShape("text", body_field="text", url_fields=("url",), title_field="title"),
)
