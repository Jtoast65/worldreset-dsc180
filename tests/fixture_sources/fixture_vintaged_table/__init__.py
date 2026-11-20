"""Fixture Source (tests only): a vintaged numeric series, shown as a table.

One Record per observed quarter and monthly release vintage. A later vintage replaces an
earlier one, and a filter naming a vintage (``vintage_month``) shows the vintages it names. Its
filters take formatted text: an upper-case series, a quarter ("2024Q3" -> "2024:Q3") and a
month. No test runs an Adapter for it, so it has no ``adapter.py``. See ``tests/fixture_sources``.
"""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    return f"{p.get('series')} {p.get('observed_period')}, vintage {p.get('vintage_month')}"


SPEC = SourceSpec(
    source_id="fixture-vintaged-table",
    adapter="FixtureVintagedTableAdapter",
    catalog={
        "name": "Fixture vintaged series (tests only)",
        "topics": ["fixture", "table", "vintage", "output"],
        "purpose": "A numeric series by quarter and monthly release vintage.",
        "fields": {"series": field("string", "Series identifier", fmt="upper"),
                   "observed_period": field("string", "Quarter measured, e.g. 2024:Q3", fmt="quarter"),
                   "vintage_month": field("string", "Release vintage YYYY-MM", fmt="month")},
        "time_semantics": "Each monthly vintage is visible at the end of the 15th of its month (New York).",
        "versions": "replace", "version_fields": ["vintage_month"], "form": "table",
        "vertical": "statistics",
        "naming": {"key": ["series"], "label": "{series}"},
        "table": {"columns": [("period", "observed_period"), ("vintage", "vintage_month"),
                              ("value", "value")],
                  "constants": ["series", "unit"], "order": ["observed_period", "vintage_month"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
