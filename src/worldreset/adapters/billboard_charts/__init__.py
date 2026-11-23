"""Billboard Hot 100 and Billboard 200 charts (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record

CHART_LABELS = {"hot-100": "Billboard Hot 100", "billboard-200": "Billboard 200"}


def title(record: Record) -> str | None:
    """"Billboard Hot 100 2024-01-20 #1: Lovin On Me by Jack Harlow"."""
    p = record.payload
    if not {"chart", "chart_week", "rank", "title", "performer"} <= p.keys():   # sparse payloads
        return None
    chart = CHART_LABELS.get(p["chart"], p["chart"])
    return f"{chart} {p['chart_week']} #{p['rank']}: {p['title']} by {p['performer']}"


SPEC = SourceSpec(
    source_id="billboard-charts",
    adapter="BillboardChartsAdapter",
    catalog={
        "name": "Billboard Hot 100 and Billboard 200 charts",
        "topics": ["number one song", "top songs", "top albums", "music charts", "Billboard",
                   "Hot 100", "Billboard 200", "chart ranking", "music"],
        "purpose": "Weekly Billboard Hot 100 (songs) and Billboard 200 (albums) rankings: rank, "
                   "title, performer, last week's rank, peak position and weeks on chart, as "
                   "Billboard posted them, including the fixes Billboard made after posting.",
        "fields": {
            "chart": field("string", "Which chart: hot-100 (Billboard Hot 100, songs) or "
                                     "billboard-200 (Billboard 200, albums)", fmt="lower"),
            "chart_week": field("string", "The chart's date as Billboard prints it, YYYY-MM-DD "
                                          "(a Saturday), a few days after it was posted", fmt="date"),
            "rank": field("integer", "Position on the chart, 1 = number one"),
            "title": field("string", "Song or album title", match="contains"),
            "performer": field("string", "Artist as credited", match="contains"),
        },
        "time_semantics": "Each chart is visible at the end of its posting day in New York "
                          "(usually the Tuesday before its chart date; Wednesday after a Monday "
                          "holiday); a fix Billboard made later is visible from the time the "
                          "re-host recorded it.",
        "versions": "replace", "form": "table",
        "vertical": "records",
        # Different artists can chart with the same title, and an album can share a song's name.
        "naming": {"key": ["chart", "title", "performer"], "label": "{title} by {performer} ({chart})"},
        "table": {"columns": [("chart", "chart"), ("week", "chart_week"), ("rank", "rank"),
                              ("title", "title"), ("performer", "performer"),
                              ("last week", "last_week"), ("peak", "peak_pos"),
                              ("weeks on chart", "wks_on_chart")],
                  "constants": [], "order": ["chart", "chart_week", "rank"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="title"),
)
