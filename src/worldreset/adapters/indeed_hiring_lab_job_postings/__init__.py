"""Indeed Hiring Lab job postings index (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"Indeed job postings index, United States (US), all sectors, total postings, 2021-01-29:
    17.71 (commit 71a02cf)"."""
    p = record.payload
    if "country" not in p:          # tests/adapters/test_registry.py: a sparse payload
        return None
    sector = "all sectors" if p["sector"] == "all" else p["sector"]
    return (f"Indeed job postings {p['measure']}, {p['country_name']} ({p['country']}), {sector}, "
            f"{p['postings']} postings, {p['date']}: {p['value']} (commit {p['commit']})")


SPEC = SourceSpec(
    source_id="indeed-hiring-lab-job-postings",
    adapter="IndeedHiringLabJobPostingsAdapter",
    catalog={
        "name": "Indeed Hiring Lab job postings index, as each weekly update printed it",
        "topics": ["job postings", "Indeed", "Hiring Lab", "labor demand", "labour demand",
                   "hiring", "job openings", "jobs", "labor market", "vacancies",
                   "occupations", "sectors"],
        "purpose": "Indeed's daily index of job postings on Indeed (2020-02-01 = 100) for the "
                   "US, Canada, the UK, Australia, Germany, France, Ireland, Spain, Italy, the "
                   "Netherlands and the euro area, total and new postings, national and by "
                   "occupational sector, as each update of Hiring Lab's GitHub repository "
                   "printed it (revisions and rewrites of history are versions), plus the old "
                   "method's % change in the postings trend of 2020-06-10 to 2021-02-04.",
        "fields": {
            "country": field("string", "Country code as Indeed writes it: US, CA, GB, AU, DE, "
                             "FR, IE, ES, IT, NL, EA (euro area)", fmt="upper"),
            "sector": field("string", "Occupational sector as printed (e.g. Software "
                            "Development, Nursing); 'all' on the national rows", match="contains"),
            "measure": field("string", "'index' (the index, from 2021-02-04, with the % change "
                             "from 2020-02-01 it printed before 2022-12-12) or 'trend' (the old "
                             "method of 2020-06-10 to 2021-02-04)", fmt="lower"),
            "postings": field("string", "'total' or 'new' postings", fmt="lower"),
            "date": field("string", "Day the value measures, YYYY-MM-DD", fmt="date"),
            "commit": field("string", "The repository commit that printed this version (7 "
                            "characters); filtering on it shows that update's values", fmt="lower"),
        },
        "time_semantics": "A value is visible from the moment the commit that printed it reached "
                          "the repository's master branch (a pull request's merge time).",
        "versions": "replace", "version_fields": ["commit"], "form": "table",
        "vertical": "statistics",
        "naming": {"key": ["country", "sector", "measure", "postings"],
                   "label": "Indeed job postings {country} {sector}: {country_name}, "
                            "{postings} postings, {measure}"},
        "table": {"columns": [("date", "date"), ("value", "value"),
                              ("not seasonally adjusted", "value_nsa"), ("unit", "unit"),
                              ("commit", "commit"), ("committed", "committed_at")],
                  "constants": ["country", "country_name", "sector", "measure", "postings"],
                  "order": ["date", "committed_at"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("url", "provenance.url")),
)
