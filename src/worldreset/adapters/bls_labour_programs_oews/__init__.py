"""BLS Occupational Employment and Wage Statistics (OEWS) releases (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"OEWS May 2024, Management Occupations (11-0000): Annual median wage 122,090 US dollars
    per year" for an estimate; the release's title and print for a release."""
    p = record.payload
    if "release_day" not in p:
        return None
    if record.payload_kind == "release_table":
        shown = p["printed"] if p.get("mark") is None else f"{p['printed']} ({p['mark']})"
        return (f"OEWS May {p['estimate_year']}, {p['occupation_title']} ({p['occupation_code']}): "
                f"{p['measure_label']} {shown} {p['unit']}")
    return f"{p['title']} (release {p['release_day']}, {p['print'].replace('_', ' ')})"


SPEC = SourceSpec(
    source_id="bls-labour-programs-oews",
    adapter="BlsLabourProgramsOewsAdapter",
    catalog={
        "name": "BLS Occupational Employment and Wage Statistics (OEWS) releases",
        "topics": ["OEWS", "OES", "wages by occupation", "employment by occupation", "occupation",
                   "median wage", "mean wage", "hourly wage", "annual wage", "pay", "salary",
                   "SOC", "labor market", "BLS", "Bureau of Labor Statistics"],
        "purpose": "Each annual OEWS news release of the U.S. Bureau of Labor Statistics (2017 "
                   "on, May 2016 to May 2025 estimates) and the national cross-industry "
                   "estimates published with it: for every occupation (SOC code, from all "
                   "occupations and the major groups down to detailed occupations) employment, "
                   "mean and percentile (10th, 25th, median, 75th, 90th) hourly and annual wages, "
                   "and their relative standard errors.",
        "fields": {
            "release_day": field("string", "Day of the release YYYY-MM-DD (embargo line)",
                                 fmt="date"),
            "estimate_year": field("integer", "The May estimates' year (released the next "
                                   "spring)"),
            "occupation_code": field("string", "SOC code, e.g. 15-1252 (00-0000 all "
                                     "occupations, NN-0000 a major group)"),
            "occupation_title": field("string", "Occupation title as printed",
                                      match="contains"),
            "occupation_group": field("string", "total, major, minor, broad or detailed",
                                      fmt="lower"),
            "measure": field("string", "tot_emp, emp_prse, h_mean, a_mean, mean_prse, "
                             "h_pct10..h_pct90, h_median, a_pct10..a_pct90, a_median",
                             fmt="lower"),
        },
        "time_semantics": "A release and its estimates are visible at 10:00 a.m. Eastern on the "
                          "release day; a release page or national file BLS changed later opens "
                          "at the end of the day it was changed (Eastern).",
        "versions": None, "form": "documents",
        "vertical": "documents", "vertical_of": {"release_table": "statistics"},
        "table_kinds": ["release_table"], "table_link": "release_day",
        "naming": {"key": ["payload_kind", "occupation_code"], "label": "{occupation_title}"},
        "table": {"columns": [("May estimates of", "estimate_year"), ("measure", "measure_label"),
                              ("value", "printed"), ("unit", "unit"), ("note", "mark")],
                  "constants": ["occupation_code", "occupation_title"],
                  "order": ["estimate_year", "measure"]},
    },
    title=title,
    shape=PayloadShape("text", body_field="text", url_fields=("url", "provenance.url"),
                       title_field="title"),
)
