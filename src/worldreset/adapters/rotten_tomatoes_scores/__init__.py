"""Rotten Tomatoes scores from Wayback (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The film and its Tomatometer, e.g. "Oppenheimer (93, m/oppenheimer_2023)"."""
    payload = record.payload
    name = payload.get("title") or payload.get("path")
    if not name:
        return None
    return f"{name} ({payload.get('tomatometer')}, {payload.get('path')})"


SPEC = SourceSpec(
    source_id="rotten-tomatoes-scores",
    adapter="RottenTomatoesScoresAdapter",
    catalog={
        "name": "Rotten Tomatoes scores",
        "topics": ["Rotten Tomatoes", "film", "Tomatometer", "audience score"],
        "purpose": "Tomatometer and audience scores from Wayback copies of a film page. "
                   "The row visible at a time is the latest capture at or before that time. "
                   "Critics' quotes and the consensus line stay in the Raw capture.",
        "fields": {
            "path": field("string", "Rotten Tomatoes path, e.g. m/oppenheimer_2023"),
            "title": field("string", "Film title from the page", match="contains"),
            "tomatometer": field("integer", "Tomatometer percent"),
            "review_count": field("integer", "Critic reviews counted"),
            "audience_score": field("integer", "Audience score percent"),
            "audience_count": field("integer", "Audience ratings counted, when the page shows it"),
            "certified": field("boolean", "Certified Fresh, when that era shows the flag"),
            "audience_verified": field("boolean", "Verified audience score, when that era shows it"),
            "since": field("datetime", "Capture whose scores this version holds"),
        },
        "time_semantics": "A score state is visible at its Wayback capture time. A later capture "
                          "that extracts the same scores is not a new version. Settlement uses "
                          "the latest capture at or before the instant.",
        "versions": "replace",
        "version_fields": ["since"],
        "form": "table",
        "table": {
            "columns": [("film", "title"), ("path", "path"), ("Tomatometer", "tomatometer"),
                        ("reviews", "review_count"), ("audience", "audience_score"),
                        ("audience ratings", "audience_count"), ("certified", "certified"),
                        ("verified", "audience_verified"), ("since", "since")],
            "constants": [],
            "order": ["path", "since"],
        },
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="title"),
)
