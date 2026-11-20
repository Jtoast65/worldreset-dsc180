"""CBO economic projections archive (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"CBO economic 2017-01, Real GDP (Percentage change, annual rate), 2018 calendar year, projected"."""
    p = record.payload
    if not {"vintage", "variable", "unit", "period", "frequency", "kind"} <= p.keys():
        return None
    return f"CBO economic {p['vintage']}, {p['variable']} ({p['unit']}), {p['period']} {p['frequency']}, {p['kind']}"


SPEC = SourceSpec(
    source_id="cbo-projections-archive-economic",
    adapter="CboProjectionsArchiveEconomicAdapter",
    catalog={
        "name": "CBO economic projections archive",
        "topics": ["GDP growth", "real GDP", "inflation", "CPI", "PCE", "unemployment",
                   "interest rates", "Treasury yields", "economic projections", "projections", "CBO"],
        "purpose": "CBO's economic projections (real GDP and its growth, inflation, unemployment, "
                   "interest rates, incomes and more, by quarter, calendar and fiscal year) as "
                   "each file printed them, history and projection, from the first archived "
                   "copy, with later corrections as versions.",
        "fields": {
            "vintage": field("string", "The projections file, YYYY-MM as CBO names it (2017-01 = "
                                       "51135-2017-01); each file is its own forecast", fmt="month"),
            "variable": field("string", "The variable as printed, e.g. Real GDP, Unemployment Rate, "
                                        "Consumer Price Index, All Urban Consumers (CPI-U)", match="contains"),
            "section": field("string", "The headings above it, e.g. Output, Prices, Labor",
                             match="contains"),
            "unit": field("string", "The printed unit, e.g. Percentage change, annual rate; Percent; "
                                    "Billions of dollars", match="contains"),
            "frequency": field("string", "quarterly, calendar year or fiscal year", fmt="lower"),
            "table": field("string", "quarterly, calendar year or fiscal year (the data sheets), "
                                     "or a report table's number (1, 2-1)", fmt="lower"),
            "period": field("string", "Target period: 2018Q3 (a quarter), 2018 (a year) or a "
                                      "span (2029-2030)"),
            "kind": field("string", "actual (history in that file: unshaded, or a column the "
                                    "file calls Actual) or projected", fmt="lower"),
            "posted": field("string", "Day this value opened, New York: the report day, a repost "
                                      "note's day, or a later copy's, YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "Each file opens at the end of its report's day (New York), however "
                          "late the Archive copied it; a value a repost note corrects at the end "
                          "of the note's day; a file saved again after its report day and its "
                          "notes (its own save time, else its Last-Modified) at that time. A "
                          "variable a repost renames or drops is retracted when the repost opens.",
        "versions": "replace", "version_fields": ["posted"], "form": "table",
        # A file prints history and projections. The projections are CBO's forecasts, so hiding
        # the forecasts vertical hides them and keeps the history; the payload kind tells the two
        # apart. One card per measure of each kind: a variable's label recurs in other sections
        # ("Federal" in real and in nominal components of GDP), so the section is in the key.
        "vertical": "statistics", "vertical_of": {"forecast": "forecasts"},
        "naming": {"key": ["payload_kind", "section", "variable", "unit", "frequency"],
                   "label": "{variable}, {unit}, {frequency} ({section}): "
                            "CBO economic {payload_kind}"},
        "table": {"columns": [("vintage", "vintage"), ("variable", "variable"), ("unit", "unit"),
                              ("frequency", "frequency"), ("period", "period"), ("value", "value"),
                              ("kind", "kind"), ("posted", "posted")],
                  "constants": [], "order": ["vintage", "variable", "frequency", "period"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.source_url", "provenance.url")),
)
