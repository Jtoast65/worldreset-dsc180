"""Census advance monthly retail and food services sales (MARTS) (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"Retail sales, Grocery stores (4451), 2020-04, seasonally adjusted, report 2020-04" (None
    for a payload without its keys)."""
    p = record.payload
    if not p.get("line") or not p.get("reference_month") or not p.get("report"):
        return None
    code = f" ({p['naics_code']})" if p.get("naics_code") else ""
    revised = ", archive numbers" if p.get("print") == "archive_revised" else ""
    return (f"Retail sales, {p['line']}{code}, {p['reference_month']}, {p['adjustment']}, "
            f"report {p['report']}{revised}")


SPEC = SourceSpec(
    source_id="census-eits",
    adapter="CensusEitsAdapter",
    catalog={
        "name": "Census advance monthly retail and food services sales (MARTS)",
        "topics": ["retail sales", "Census", "Census Bureau", "consumer spending",
                   "advance monthly retail", "MARTS", "food services", "restaurants",
                   "gasoline stations", "nonstore retailers", "e-commerce", "consumer demand"],
        "purpose": "Every Advance Monthly Retail Trade report from December 2016 (released "
                   "2017-01-13) to July 2026: sales in millions of dollars by kind of business "
                   "(NAICS), not adjusted and seasonally adjusted, for the advance month, the two "
                   "months before it and the same two months a year earlier, with the percent "
                   "changes Table 2 prints, as each report printed them.",
        "fields": {
            "report": field("string", "The report's advance month YYYY-MM (adv2004 = 2020-04)",
                            fmt="month"),
            "naics": field("string", "The NAICS code as printed (441, 4411,4412), or a slug for a "
                           "total line (retail-food-services-total, gafo)", fmt="lower"),
            "reference_month": field("string", "The month the sales are for, YYYY-MM", fmt="month"),
            "adjusted": field("boolean", "True: adjusted for seasonal variation and holiday and "
                              "trading-day differences (not for price changes)"),
            "print": field("string", "first_print, or archive_revised for the archive PDF's "
                           "numbers where a release-day copy printed others", fmt="lower"),
        },
        "time_semantics": "A report opens at 8:30 a.m. New York on its release day, which its "
                          "PDF prints and MARTSreleasedates.xlsx lists; numbers the archive PDF "
                          "changed after release open at its first Wayback capture.",
        "versions": "replace", "version_fields": ["report", "print"],
        "form": "table",
        "vertical": "statistics",
        "naming": {"key": ["naics"], "label": "{line}"},
        "table": {"columns": [("month", "reference_month"), ("line", "line"),
                              ("NAICS", "naics_code"), ("adjustment", "adjustment"),
                              ("sales $M", "sales"), ("as printed", "printed"),
                              ("estimate", "estimate"),
                              ("% from prior month", "pct_change_prior_month"),
                              ("% from year ago", "pct_change_year_ago"),
                              ("report", "report"), ("released", "release_day")],
                  "constants": ["unit"],
                  "order": ["naics", "adjusted", "reference_month", "report"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
