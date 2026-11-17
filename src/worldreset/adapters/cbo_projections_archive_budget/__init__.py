"""CBO 10-year budget projections archive (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"CBO budget 2019-08, Table 1-1 Deficit (-) or Surplus / On-budget, 2021 (billions of dollars)"."""
    p = record.payload
    if not {"vintage", "table", "line", "period", "unit"} <= p.keys():
        return None
    line = f"{p['section']} / {p['line']}" if p.get("section") else p["line"]
    return f"CBO budget {p['vintage']}, Table {p['table']} {line}, {p['period']} ({p['unit']})"


SPEC = SourceSpec(
    source_id="cbo-projections-archive-budget",
    adapter="CboProjectionsArchiveBudgetAdapter",
    catalog={
        "name": "CBO 10-year budget projections archive",
        "topics": ["deficit", "debt", "budget", "revenue", "outlays", "spending", "projections",
                   "baseline", "federal budget", "CBO"],
        "purpose": "CBO's 10-year budget projections (deficit, debt held by the public, revenues, "
                   "outlays by category, in dollars and as a percent of GDP) as each baseline file "
                   "printed them, from the first archived copy, with later corrections as versions.",
        "fields": {
            "vintage": field("string", "The projections file, YYYY-MM as CBO names it (2019-08 = "
                                       "51118-2019-08); each file is its own forecast", fmt="month"),
            "table": field("string", "Table number as printed, with its title in table_title: 1-1 "
                                     "(CBO's Baseline Budget Projections), 1-2, A-1 ..."),
            "table_title": field("string", "The table's printed title", match="contains"),
            "section": field("string", "The headings above the line, e.g. Revenues / Individual "
                                       "income taxes", match="contains"),
            "line": field("string", "The line label as printed, e.g. Deficit (-) or Surplus, Debt "
                                    "held by the public", match="contains"),
            "unit": field("string", "billions of dollars or percent of GDP"),
            "fiscal_year": field("integer", "Fiscal year the value is for (empty for multi-year totals)"),
            "period": field("string", "Fiscal year (2020) or a printed total's span (2020-2029)"),
            "posted": field("string", "Day this value opened: the report day, or the day of the "
                                      "repost note that changed it, YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "Each file opens at the end of its report's day (New York); a table a "
                          "repost note corrects opens at the end of the note's day.",
        "versions": "replace", "version_fields": ["posted"], "form": "table",
        "table": {"columns": [("vintage", "vintage"), ("table", "table"), ("section", "section"),
                              ("line", "line"), ("unit", "unit"), ("period", "period"),
                              ("value", "value"), ("posted", "posted")],
                  "constants": [], "order": ["vintage", "table", "line", "period"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.source_url", "provenance.url")),
)
