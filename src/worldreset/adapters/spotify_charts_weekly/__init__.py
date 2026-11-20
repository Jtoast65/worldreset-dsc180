"""Spotify weekly charts (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The charted name, with the week, chart and rank."""
    payload = record.payload
    if "name" not in payload:           # a sparse payload; the Adapter writes every key
        return None
    return f"{payload['name']} ({payload['week']} {payload['chart']} #{payload['rank']})"


SPEC = SourceSpec(
    source_id="spotify-charts-weekly",
    adapter="SpotifyChartsWeeklyAdapter",
    catalog={
        "name": "Spotify weekly charts",
        "topics": ["Spotify", "music", "charts", "streaming"],
        "purpose": "Spotify's global weekly Top 50 songs, albums and artists from November 2021: "
                   "one row per chart week, chart and rank. No streams.",
        "fields": {
            "week": field("string", "The Thursday that ends the chart week (YYYY-MM-DD)",
                          fmt="date"),
            "chart": field("string", "songs, albums or artists"),
            "rank": field("integer", "Rank on that chart (1-50)"),
            "name": field("string", "Track, album or artist name", match="contains"),
            "artist": field("string", "Credited artists, comma-separated; empty on the artists chart",
                            match="contains"),
            "uri": field("string", "Spotify URI of the track, album or artist"),
        },
        "time_semantics": "A chart week opens at the first Wayback capture of Spotify's charts "
                          "endpoint that shows it. A later capture of the same week adds nothing.",
        "versions": None,
        "form": "table",
        "vertical": "records",
        # One card per song, album or artist, by Spotify's URI, named by its own name (the
        # artist chart's rows have no artist of their own). The chart tells a title track from
        # its album ("Happier Than Ever"); "Spotify" in every label would match every group.
        "naming": {"key": ["uri"], "label": "{name} ({chart})"},
        "table": {
            "columns": [("week", "week"), ("chart", "chart"), ("rank", "rank"),
                        ("name", "name"), ("artist", "artist"), ("uri", "uri")],
            "constants": [],
            "order": ["week", "chart", "rank"],
        },
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="name"),
)
