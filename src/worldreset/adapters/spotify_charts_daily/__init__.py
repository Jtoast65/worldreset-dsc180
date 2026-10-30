"""Spotify daily charts (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The track and who performs it, with the chart day, region, chart and rank."""
    payload = record.payload
    track = payload.get("track")
    if not track:
        return None
    artist = payload.get("artist") or ""
    prefix = f"{artist} - " if artist else ""
    return (f"{prefix}{track} ({payload.get('date')} {payload.get('region')} "
            f"{payload.get('chart')} #{payload.get('rank')})")


SPEC = SourceSpec(
    source_id="spotify-charts-daily",
    adapter="SpotifyChartsDailyAdapter",
    catalog={
        "name": "Spotify daily charts",
        "topics": ["Spotify", "music", "charts", "streaming"],
        "purpose": "Daily Top 200 and Viral 50 rows (track, artist, streams, track id) for one "
                   "chart date, region and rank. A later copy of the same chart date adds nothing.",
        "fields": {
            "date": field("string", "Chart date (YYYY-MM-DD)", fmt="date"),
            "region": field("string", "Chart region code, such as global or us"),
            "chart": field("string", "top200 or viral50"),
            "rank": field("integer", "Rank on that chart"),
            "track": field("string", "Track title as the chart prints it", match="contains"),
            "artist": field("string", "Artist as the chart prints it", match="contains"),
            "streams": field("integer", "Streams that day; null on viral50"),
            "track_id": field("string", "Spotify track id"),
        },
        "time_semantics": "A Kaggle row opens at the end of the UTC day after the chart date. "
                          "A kworb row opens at the first Wayback capture that shows that chart "
                          "date. A later capture of the same date is not a new Record.",
        "versions": None,
        "form": "table",
        "table": {
            "columns": [("date", "date"), ("region", "region"), ("chart", "chart"),
                        ("rank", "rank"), ("track", "track"), ("artist", "artist"),
                        ("streams", "streams"), ("track id", "track_id")],
            "constants": [],
            "order": ["date", "region", "chart", "rank"],
        },
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="track"),
)
