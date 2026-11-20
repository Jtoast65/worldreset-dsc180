"""Fixture Source (tests only): survey probability distributions, shown as a table.

One Record per survey and target year, holding a list of probability buckets. A later survey
replaces an earlier one; a filter naming a survey (``survey_release``) or a horizon shows the
versions it names. ``target_year`` and ``horizon_years`` are integer filters. No test runs an
Adapter for it, so it has no ``adapter.py``. See ``tests/fixture_sources``.
"""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    return f"Survey of {p.get('target', 'forecast')} {p.get('target_year')}, survey {p.get('survey_release')}"


SPEC = SourceSpec(
    source_id="fixture-survey-distribution",
    adapter="FixtureSurveyDistributionAdapter",
    catalog={
        "name": "Fixture forecast survey distributions (tests only)",
        "topics": ["fixture", "table", "survey", "probability", "jobless rate"],
        "purpose": "Mean probability distribution of a yearly rate by survey and target year.",
        "fields": {"target_year": field("integer", "Forecast target year"),
                   "survey_release": field("string", "Survey quarter, e.g. 2024:Q3", fmt="quarter"),
                   "horizon_years": field("integer", "Target year minus survey year")},
        "time_semantics": "Each survey is visible at the end of its official release day (New York).",
        "versions": "replace", "version_fields": ["survey_release", "horizon_years"], "form": "table",
        "vertical": "forecasts",
        "naming": {"key": ["target_year"], "label": "Jobless rate in {target_year}"},
        "table": {"columns": [("survey", "survey_release"), ("target_year", "target_year"),
                              ("probabilities", "buckets"), ("total", "reported_total_percent")],
                  "constants": ["target", "unit", "probability_unit", "aggregate"],
                  "order": ["target_year", "survey_release"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
