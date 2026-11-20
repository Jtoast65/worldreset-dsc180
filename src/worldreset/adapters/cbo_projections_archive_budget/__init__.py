"""CBO 10-year budget projections archive (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"CBO budget 2019-08, Table 1-1: Deficit (-) or Surplus, 2020 (billions of dollars,
    projected)"; "CBO budget 2023-05, Supplemental 2: ..." for a table named, not numbered."""
    p = record.payload
    if not {"vintage", "table", "line", "column", "unit", "kind"} <= p.keys():
        return None
    table = p["table"].capitalize() if p["table"][0].islower() else f"Table {p['table']}"
    return f"CBO budget {p['vintage']}, {table}: {p['line']}, {p['column']} ({p['unit']}, {p['kind']})"


SPEC = SourceSpec(
    source_id="cbo-projections-archive-budget",
    adapter="CboProjectionsArchiveBudgetAdapter",
    catalog={
        "name": "CBO 10-year budget projections archive",
        "topics": ["deficit", "debt", "budget", "revenue", "outlays", "spending", "projections",
                   "baseline", "federal budget", "CBO"],
        "purpose": "CBO's 10-year budget projections (deficit, debt held by the public, revenues, "
                   "outlays by category, in dollars and as a percentage of GDP) as each baseline "
                   "file printed them, from the first archived copy, with later corrections as "
                   "versions.",
        "fields": {
            "vintage": field("string", "The projections file, YYYY-MM as CBO names it (2019-08 = "
                                       "51118-2019-08); each file is its own forecast", fmt="month"),
            "table": field("string", "The workbook's table: 1-1 (the baseline by category), 1-2, "
                                     "A-1, 1-4 supplement, supplemental 1, summary 1 ..."),
            "table_title": field("string", "The table's printed title", match="contains"),
            "section": field("string", "The headings above the line, e.g. Revenues, or Outlays / "
                                       "Total", match="contains"),
            "line": field("string", "The line label as printed, e.g. Deficit (-) or Surplus, Debt "
                                    "Held by the Public, Individual income taxes", match="contains"),
            "unit": field("string", "billions of dollars, percentage of GDP, percent, trillions "
                                    "of dollars", match="contains"),
            "fiscal_year": field("integer", "Fiscal year the value is for (empty for a span)"),
            "period": field("string", "Fiscal year (2020) or a span (2020-2029: a printed total "
                                      "or average, as column says)"),
            "kind": field("string", "actual (the file's column says Actual) or projected",
                          fmt="lower"),
            "posted": field("string", "Day this value opened, New York: the report day, a repost "
                                      "note's day, or a later copy's, YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "Each file opens at the end of its report's day (New York), however "
                          "late the Archive copied it; a table a repost note corrects at the end "
                          "of the note's day; a file saved again after its report day and its "
                          "notes (its own save time, else its Last-Modified) at that time. A "
                          "line a repost renames or drops is retracted when the repost opens.",
        "versions": "replace", "version_fields": ["posted"], "form": "table",
        # A file prints history and projections. The projections are CBO's forecasts, so hiding
        # the forecasts vertical hides them and keeps the history; the payload kind tells the two
        # apart. No naming: each report numbers its tables its own way (table 5 is discretionary
        # spending in 2020-03 and the changes since February in 2023-05) and their titles name the
        # report, so no set of fields picks one line across files. Its rows are found by naming
        # the Source.
        "vertical": "statistics", "vertical_of": {"forecast": "forecasts"},
        "table": {"columns": [("vintage", "vintage"), ("table", "table"), ("section", "section"),
                              ("line", "line"), ("unit", "unit"), ("period", "column"),
                              ("value", "value"), ("kind", "kind"), ("posted", "posted")],
                  "constants": [], "order": ["vintage", "table", "line", "period"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.source_url", "provenance.url")),
)
