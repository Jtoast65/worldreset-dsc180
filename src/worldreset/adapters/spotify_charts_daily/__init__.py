"""Spotify daily charts (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The track and who performs it, with the chart day, region, chart and rank."""
    payload = record.payload
    if "track" not in payload:          # a sparse payload; the Adapter writes every key
        return None
    return (f"{payload['artist']} - {payload['track']} ({payload['date']} {payload['region']} "
            f"{payload['chart']} #{payload['rank']})")


SPEC = SourceSpec(
    source_id="spotify-charts-daily",
    adapter="SpotifyChartsDailyAdapter",
    catalog={
        "name": "Spotify daily charts",
        "topics": ["Spotify", "music", "charts", "streaming"],
        "purpose": "Spotify's daily Top 200 and Viral 50 for the world (global) and the United "
                   "States (us): one row per chart date, region, chart and rank, with the track, "
                   "its artists, streams and Spotify track id.",
        "fields": {
            "date": field("string", "Chart date (YYYY-MM-DD)", fmt="date"),
            "region": field("string", "global (the world) or us (the United States)"),
            "chart": field("string", "top200 or viral50 (Viral 50 through 2021-12-31 only)"),
            "rank": field("integer", "Rank on that chart; Viral 50 sometimes prints a rank 51"),
            "track": field("string", "Track title, not always as the chart printed it: to 2021 "
                                     "Spotify's catalogue title of 2022 (up to a fifth of a "
                                     "chart's titles differ, a feat. or - Edit added or dropped); "
                                     "from 2022 kworb's title without features", match="contains"),
            "artist": field("string", "The track's artists, comma-separated; from 2022 the "
                                      "artists kworb links, sometimes only the lead", match="contains"),
            "streams": field("integer", "Streams that day; null on viral50"),
            "track_id": field("string", "Spotify track id (22 characters): to 2021 the id the "
                                        "chart printed; from 2022 the id kworb links, another id "
                                        "of the same recording on about one row in seven"),
            "trend": field("string", "Movement since the previous chart: SAME_POSITION, MOVE_UP, "
                                     "MOVE_DOWN or NEW_ENTRY (a re-entry included)"),
        },
        "time_semantics": "A chart of 2017-2021 (Kaggle's re-host) opens at the end of the UTC "
                          "day after its chart date, or earlier at a Wayback copy of kworb's "
                          "mirror that prints its ranks and streams; one from 2022 (kworb only) "
                          "opens at the copy that first shows it. A later capture adds nothing.",
        "versions": None,
        "form": "table",
        "vertical": "records",
        # One card per track, by Spotify's id: titles repeat across artists. The label is the
        # track's own name: "Spotify" in every label would match every track.
        "naming": {"key": ["track_id"], "label": "{track} by {artist}"},
        "table": {
            "columns": [("date", "date"), ("region", "region"), ("chart", "chart"),
                        ("rank", "rank"), ("track", "track"), ("artist", "artist"),
                        ("streams", "streams"), ("track id", "track_id"), ("trend", "trend")],
            "constants": [],
            "order": ["date", "region", "chart", "rank"],
        },
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="track"),
)
