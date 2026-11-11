"""Philadelphia Fed Survey of Professional Forecasters (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record

VARIABLE_CODES = (
    "RGDP Real GDP; NGDP Nominal GDP; PGDP GDP price index; CPROF Corporate profits after tax; "
    "UNEMP Unemployment rate; EMP Nonfarm payroll employment; INDPROD Industrial production; "
    "HOUSING Housing starts; TBILL 3-month Treasury bill rate; TBOND 10-year Treasury bond rate; "
    "BOND Moody's Aaa yield; BAABOND Moody's Baa yield; RCONSUM Real consumption; RNRESIN Real "
    "nonresidential investment; RRESINV Real residential investment; RFEDGOV Real federal "
    "government; RSLGOV Real state and local government; RCBI Real change in inventories; REXPORT "
    "Real net exports; CPI CPI inflation; CORECPI Core CPI inflation; PCE PCE inflation; COREPCE "
    "Core PCE inflation; CPI5YR, CPI10, PCE5YR, PCE10 long-term inflation; RECESS Probability of "
    "a decline in real GDP")


def title(record: Record) -> str | None:
    """"SPF 2025:Q1 Real GDP (RGDP) 2025:Q2"; None for a payload without variable or target."""
    p = record.payload
    if not p.get("variable") or not p.get("target_period"):
        return None
    return f"SPF {p.get('survey')} {p.get('label')} ({p['variable']}) {p['target_period']}"


SPEC = SourceSpec(
    source_id="spf",
    adapter="SpfAdapter",
    catalog={
        "name": "Philadelphia Fed Survey of Professional Forecasters",
        "topics": ["GDP growth", "real GDP", "inflation", "CPI", "PCE", "core inflation",
                   "unemployment", "jobs", "payroll employment", "interest rates",
                   "Treasury yields", "recession probability", "economic forecasts",
                   "consensus forecast", "survey of professional forecasters", "Philadelphia Fed"],
        "purpose": "Median forecasts of the Philadelphia Fed's quarterly Survey of Professional "
                   "Forecasters for U.S. GDP growth, inflation, unemployment, jobs, rates and the "
                   "probability of a GDP decline: per survey, variable and target quarter or year, "
                   "the median level, the printed growth rate (% change, annual rate) and, on "
                   "annual rows, the mean probability bins; each value as the release printed it.",
        "fields": {
            "survey": field("string", "Survey quarter, e.g. 2025:Q1 (a new survey is a new "
                            "forecast, not a revision)", fmt="quarter"),
            "variable": field("string", f"Variable code with its label: {VARIABLE_CODES}",
                              fmt="upper"),
            "target_period": field("string", "Forecast target: a quarter (2025:Q2), a year "
                                   "(2026) or a long-term span (next 10 years)"),
            "horizon": field("string", "quarterly, annual or long-term"),
            "revision": field("string", "printed (the release) or the date of the erratum that "
                              "changed the value, e.g. 2025-05-16"),
        },
        "time_semantics": "Each survey is visible at the end of its News Release Date (New York); "
                          "a value an erratum changed is a later version at the end of the "
                          "erratum's day.",
        "versions": "replace", "version_fields": ["revision"], "form": "table",
        "table": {"columns": [("survey", "survey"), ("variable", "variable"), ("label", "label"),
                              ("target", "target_period"), ("value", "value"), ("unit", "unit"),
                              ("growth", "growth"), ("probabilities", "probabilities"),
                              ("kind", "kind"), ("revision", "revision")],
                  "constants": [], "order": ["survey", "variable", "target_period"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
