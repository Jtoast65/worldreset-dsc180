"""BLS Job Openings and Labor Turnover (JOLTS) news releases (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"JOLTS job openings rate, Total private, seasonally adjusted, 2025-12: 4.1 (release
    2026-02-05, first print)" for a table row; the release's title and print for a release."""
    p = record.payload
    if "release_day" not in p:
        return None
    if record.payload_kind == "release_table":
        mark = " (preliminary)" if p.get("preliminary") else ""
        return (f"{p['series_title']}, {p['period']}: {p['printed']}{mark} "
                f"(release {p['release_day']}, {p['print'].replace('_', ' ')})")
    return f"{p['title']} (release {p['release_day']}, {p['print'].replace('_', ' ')})"


SPEC = SourceSpec(
    source_id="bls-labour-programs-jolts",
    adapter="BlsLabourProgramsJoltsAdapter",
    catalog={
        "name": "BLS Job Openings and Labor Turnover (JOLTS) news releases",
        "topics": ["JOLTS", "job openings", "job vacancies", "hires", "quits", "layoffs",
                   "layoffs and discharges", "separations", "labor turnover", "labor market",
                   "labour market", "employment", "BLS", "Bureau of Labor Statistics",
                   "establishment size"],
        "purpose": "Each monthly JOLTS news release of the U.S. Bureau of Labor Statistics "
                   "(2017 on): its text, and every value of its tables as that release printed "
                   "it, job openings, hires, total separations, quits, layoffs and discharges and "
                   "other separations, levels (thousands) and rates (%), by industry, region and "
                   "(from 2023) establishment size class, seasonally adjusted and not, for the "
                   "months (and, in March, the years) each release prints; plus the September "
                   "2025 release BLS did not publish.",
        "fields": {
            "release_day": field("string", "Day of the release YYYY-MM-DD (embargo line)",
                                 fmt="date"),
            "print": field("string", "first_print, or reissue_YYYY-MM-DD for a release BLS "
                           "changed after its release day"),
            "series": field("string", "The series: measure | section | row | level or rate | "
                            "seasonal adjustment, lower case, e.g. 'quits|industry|total "
                            "private|rate|seasonally adjusted'", fmt="lower"),
            "measure": field("string", "Job openings, Hires, Total separations, Quits, Layoffs "
                             "and discharges, Other separations (Annual ... in March tables)",
                             match="contains"),
            "row": field("string", "The row as printed: an industry, region or size class",
                         match="contains"),
            "kind": field("string", "level (thousands) or rate (%)", fmt="lower"),
            "seasonal_adjustment": field("string", "seasonally adjusted or not seasonally "
                                         "adjusted", fmt="lower"),
            "period": field("string", "Month (YYYY-MM) or year (YYYY) the value is for"),
            "preliminary": field("boolean", "True for a month the release marks (p)"),
        },
        "time_semantics": "A release's first print is visible at 10:00 a.m. Eastern on its "
                          "release day; a release BLS reissued later is a new print at the end of "
                          "the day it was reissued (Eastern).",
        "versions": "replace", "version_fields": ["release_day", "print"],
        "form": "documents",
        "vertical": "documents", "vertical_of": {"release_table": "statistics"},
        "table_kinds": ["release_table"], "table_link": "release_day",
        "naming": {"key": ["payload_kind", "series"], "label": "{series_title}"},
        "table": {"columns": [("period", "period"), ("value", "printed"),
                              ("preliminary", "preliminary"), ("release", "release_day"),
                              ("print", "print")],
                  "constants": ["series_title", "unit"], "order": ["period"]},
    },
    title=title,
    shape=PayloadShape("text", body_field="text", url_fields=("url", "provenance.url"),
                       title_field="title"),
)
