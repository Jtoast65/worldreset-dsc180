"""Spotify weekly charts (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The charted name, with the week, chart and rank."""
    name = record.payload.get("name")
    if not name:
        return None
    return (f"{name} ({record.payload.get('week')} {record.payload.get('chart')} "
            f"#{record.payload.get('rank')})")


SPEC = SourceSpec(
    source_id="spotify-charts-weekly",
    adapter="SpotifyChartsWeeklyAdapter",
    catalog={
        "name": "Spotify weekly charts",
        "topics": ["Spotify", "music", "charts", "streaming"],
        "purpose": "Global weekly songs, albums and artists: one row is a chart week, a chart "
                   "and a rank. Streams are not in this Source. A later capture of the same "
                   "week adds nothing.",
        "fields": {
            "week": field("string", "Chart week date as the payload prints it (YYYY-MM-DD)",
                          fmt="date"),
            "chart": field("string", "songs, albums or artists"),
            "rank": field("integer", "Rank on that chart"),
            "name": field("string", "Track, album or artist name", match="contains"),
            "artist": field("string", "Credited artists, when the chart names them"),
        },
        "time_semantics": "A chart week opens at the first Wayback capture whose payload date "
                          "is that week. There is no end-of-day rule and no later version.",
        "versions": None,
        "form": "table",
        "table": {
            "columns": [("week", "week"), ("chart", "chart"), ("rank", "rank"),
                        ("name", "name"), ("artist", "artist")],
            "constants": [],
            "order": ["week", "chart", "rank"],
        },
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="name"),
)
