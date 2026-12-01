"""Indeed Hiring Lab AI tracker (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"Indeed AI tracker, United States (US): share of job postings mentioning AI or GenAI,
    2024-03-31: 2.49% (commit 963076f)"."""
    p = record.payload
    if "country" not in p:          # tests/adapters/test_registry.py: a sparse payload
        return None
    category = "" if p["category"] == "all" else f", {p['category']}"
    return (f"Indeed AI tracker, {p['country_name']} ({p['country']}){category}: "
            f"{p['measure_label']}, {p['date']}: {p['value']}% (commit {p['commit']})")


SPEC = SourceSpec(
    source_id="indeed-hiring-lab-ai-tracker",
    adapter="IndeedHiringLabAiTrackerAdapter",
    catalog={
        "name": "Indeed Hiring Lab AI tracker: share of job postings mentioning AI, as each "
                "update printed it",
        "topics": ["AI jobs", "artificial intelligence", "generative AI", "GenAI", "AI adoption",
                   "job postings", "Indeed", "Hiring Lab", "labor market", "hiring"],
        "purpose": "The daily share (%) of job postings on Indeed that mention AI or generative "
                   "AI terms, for the US, Canada, the UK, Australia, Germany, France, Ireland, "
                   "Spain, Italy and the Netherlands, as each update of Hiring Lab's GitHub "
                   "repository printed it (from 2024-04-29; a changed value is a new version). "
                   "The generative-AI share ends on 2025-08-15, when Indeed removed it.",
        "fields": {
            "country": field("string", "Country code as Indeed writes it: US, CA, GB, AU, DE, "
                             "FR, IE, ES, IT, NL", fmt="upper"),
            "measure": field("string", "'AI' (postings mentioning AI or GenAI terms) or 'GenAI' "
                             "(generative AI only, to 2025-08-15)"),
            "category": field("string", "Occupational category of the 2025-06-18 GenAI file; "
                              "'all' on every other row", match="contains"),
            "date": field("string", "Day the share measures, YYYY-MM-DD", fmt="date"),
            "commit": field("string", "The repository commit that printed this version (7 "
                            "characters); filtering on it shows that update's values", fmt="lower"),
        },
        "time_semantics": "A value is visible from the moment the commit that printed it reached "
                          "the repository's main branch (a pull request's merge time).",
        "versions": "replace", "version_fields": ["commit"], "form": "table",
        "vertical": "statistics",
        "naming": {"key": ["country", "measure", "category"],
                   "label": "Indeed AI tracker {country}: {country_name}, {measure_label}"},
        "table": {"columns": [("date", "date"), ("share %", "value"), ("commit", "commit"),
                              ("committed", "committed_at")],
                  "constants": ["country", "country_name", "measure", "measure_label",
                                "category", "unit"],
                  "order": ["date", "committed_at"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("url", "provenance.url")),
)
