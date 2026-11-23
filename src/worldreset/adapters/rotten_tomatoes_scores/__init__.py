"""Rotten Tomatoes scores from Wayback (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The film and its Tomatometer, e.g. "Oppenheimer (93, m/oppenheimer_2023)"."""
    payload = record.payload
    # Every Record of this Source is a score row; the research Tools also pass sparse payloads.
    if "title" not in payload:
        return None
    return f"{payload['title']} ({payload['tomatometer']}, {payload['path']})"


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
            "title": field("string", "Film title as the page names it", match="contains"),
            "tomatometer": field("integer", "Tomatometer percent; null before the film has one"),
            "review_count": field("integer", "Critic reviews the Tomatometer counts"),
            "certified": field("boolean", "Certified Fresh; null without a Tomatometer"),
            "audience_score": field("integer", "Audience score percent the page shows; null when it shows none"),
            "audience_count": field("integer", "Audience ratings the audience score is computed from"),
            "audience_verified": field("boolean", "The audience score is of verified ticket buyers, "
                                                  "not of all users"),
            "audience_certified": field("boolean", "The audience score's certified badge, on pages that show one"),
            "since": field("datetime", "Capture whose scores this version holds"),
        },
        "time_semantics": "A score state is visible from the Wayback capture it was read from. A later "
                          "capture with the same scores is not a new version. Settlement uses the "
                          "latest capture at or before the instant.",
        "versions": "replace",
        "version_fields": ["since"],
        "form": "table",
        # A film's scores as measured at each capture, not a ranking of films: statistics.
        "vertical": "statistics",
        # One card per film page; its last row in table order is the latest capture. The label
        # is the film's title alone: "Rotten Tomatoes" in every label would match every film.
        "naming": {"key": ["path"], "label": "{title}"},
        "table": {
            "columns": [("film", "title"), ("path", "path"), ("Tomatometer", "tomatometer"),
                        ("reviews", "review_count"), ("certified", "certified"),
                        ("audience", "audience_score"), ("audience ratings", "audience_count"),
                        ("verified", "audience_verified"), ("audience certified", "audience_certified"),
                        ("since", "since")],
            "constants": [],
            "order": ["path", "since"],
        },
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="title"),
)
