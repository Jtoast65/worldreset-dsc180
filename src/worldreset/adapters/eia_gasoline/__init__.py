"""EIA weekly retail gasoline prices (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The series name and survey week; None for a payload without them."""
    p = record.payload
    if not p.get("name") or not p.get("week"):
        return None
    return f"{p['name']}, week of {p['week']}"


SPEC = SourceSpec(
    source_id="eia-gasoline",
    adapter="EiaGasolineAdapter",
    catalog={
        "name": "EIA weekly retail gasoline prices",
        "topics": ["gasoline", "fuel prices", "energy", "retail prices", "eia"],
        "purpose": "EIA's weekly U.S. retail gasoline prices by grade, formulation and area "
                   "(dollars per gallon), one value per Monday survey week.",
        "fields": {
            "series": field("string", "EIA series id, e.g. EMM_EPMR_PTE_NUS_DPG (U.S. regular)",
                            fmt="upper"),
            "week": field("string", "Survey week (its Monday) YYYY-MM-DD", fmt="date"),
            "name": field("string", "Series name, e.g. 'Colorado Regular'", match="contains"),
        },
        "time_semantics": "Each week's prices are visible at their release: Monday 17:00 New York "
                          "until March 2025, Tuesday 10:00 from the week of 2025-04-07, a day "
                          "later after a holiday, or on the later day archived copies show.",
        "versions": None, "form": "table",
        # One card per EIA series; its printed name already says area, grade and unit.
        "vertical": "statistics",
        "naming": {"key": ["series"], "label": "{name}"},
        "table": {"columns": [("week", "week"), ("series", "series"), ("name", "name"),
                              ("value", "value"), ("release_day", "release_day"), ("flag", "flag")],
                  "constants": ["unit"], "order": ["week", "series"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
