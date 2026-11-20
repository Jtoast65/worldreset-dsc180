"""Philadelphia Fed Real-Time Data Set for Macroeconomists (RTDSM) (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"RTDSM PCPI (CPI-U, all items ...) 2016:10, vintage PCPI16M12"."""
    p = record.payload
    # Every Record the Adapter writes has these keys; tests/adapters/test_registry.py calls every
    # Source's title on an empty payload too, and that one gets None.
    if not p:
        return None
    return (f"RTDSM {p['variable']} ({p['variable_label']}) {p['observation']}, "
            f"vintage {p['vintage']}")


SPEC = SourceSpec(
    source_id="rtdsm",
    adapter="RtdsmAdapter",
    catalog={
        "name": "Philadelphia Fed Real-Time Data Set (RTDSM): CPI, core CPI, payrolls, "
                "unemployment rate, real and nominal GDP",
        "topics": ["inflation", "CPI", "consumer prices", "core inflation", "core CPI",
                   "GDP", "GDP growth", "real GDP", "nominal GDP", "economic growth",
                   "employment", "payrolls", "jobs", "unemployment", "unemployment rate",
                   "real-time data", "vintages", "revisions", "first release"],
        "purpose": "U.S. macro series as each monthly vintage printed them (what was known at "
                   "the time, revisions included): CPI and core CPI with their m/m and y/y % "
                   "change, nonfarm payrolls with the monthly change in thousands, the "
                   "unemployment rate, and real and nominal GDP with q/q growth at an annual "
                   "rate, each change computed inside one vintage.",
        "fields": {
            "variable": field("string", "Variable code: PCPI (CPI-U, all items: headline "
                              "inflation), PCPIX (core CPI-U, less food and energy), EMPLOY "
                              "(nonfarm payroll employment), RUC (unemployment rate), ROUTPUT "
                              "(real GDP), NOUTPUT (nominal GDP); variable_label spells it out",
                              fmt="upper"),
            "observation": field("string", "Period measured as RTDSM prints it: 2016:10 for a "
                                 "month, 2016:Q3 for a quarter"),
            "vintage": field("string", "Vintage that printed the value, e.g. PCPI16M12 "
                             "(December 2016) or RUC17Q1; filtering on it shows that vintage",
                             fmt="upper"),
        },
        "time_semantics": "A CPI, core CPI, payroll or unemployment vintage is visible at the "
                          "BLS 08:30 New York release of its newest month; a GDP vintage at "
                          "the end of the 15th of its month, New York, or at the BEA release "
                          "after it that the vintage was held for.",
        "versions": "replace", "version_fields": ["vintage"], "form": "table",
        "vertical": "statistics",
        # One card per variable; its last row in table order is the latest vintage's latest value.
        "naming": {"key": ["variable"],
                   "label": "{variable_label}, real-time vintages (Philadelphia Fed RTDSM)"},
        # unit is a column: real GDP's base year changes between vintages.
        "table": {"columns": [("observation", "observation"), ("vintage", "vintage"),
                              ("value", "value"), ("unit", "unit"), ("change", "change"),
                              ("y/y %", "change_yoy"), ("kind", "kind"), ("flag", "flag")],
                  "constants": ["variable", "variable_label", "change_label"],
                  "order": ["observation", "vintage_month"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
