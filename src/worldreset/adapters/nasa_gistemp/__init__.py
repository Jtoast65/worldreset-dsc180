"""NASA GISTEMP global temperature, every vintage (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"GISTEMP global land-ocean anomaly 2026-10: 1.55 degC (vintage 2026-10)"."""
    p = record.payload
    if not p.get("month") or p.get("anomaly_c") is None:
        return None
    return (f"GISTEMP global land-ocean anomaly {p['month']}: {p['anomaly_c']:.2f} degC "
            f"(vintage {p.get('vintage')})")


SPEC = SourceSpec(
    source_id="nasa-gistemp",
    adapter="NasaGistempAdapter",
    catalog={
        "name": "NASA GISTEMP global land-ocean temperature anomaly, every vintage",
        "topics": ["NASA", "GISS", "GISTEMP", "global temperature", "global warming", "climate",
                   "temperature anomaly", "warmest month", "warmest year", "climate change",
                   "land-ocean temperature index"],
        "purpose": "NASA GISS's global land-ocean temperature index (GLB.Ts+dSST): each month's "
                   "anomaly from the 1951-1980 mean in degrees Celsius, from 1880, as each "
                   "monthly release (vintage) printed it, with revisions as new versions.",
        "fields": {
            "month": field("string", "The month the anomaly is for, YYYY-MM", fmt="month"),
            "vintage": field("string", "The release that printed it: the latest month in that "
                             "copy of the table (YYYY-MM), with @<capture time> for a "
                             "correction within a release"),
        },
        "time_semantics": "A release's values are visible at the time NASA's release-dates page "
                          "gives (11:00 New York), or at the capture of the first copy holding "
                          "them when no such time holds; a correction at its copy's capture.",
        "versions": "replace",
        "version_fields": ["vintage"],
        "form": "table",
        "vertical": "statistics",
        "naming": {"key": ["payload_kind"],
                   "label": "GISTEMP global temperature anomaly (NASA land-ocean index)"},
        "table": {"columns": [("month", "month"), ("anomaly degC", "anomaly_c"),
                              ("vintage", "vintage"), ("table", "table")],
                  "constants": ["series", "unit"],
                  "order": ["month", "vintage"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
