"""Philadelphia Fed Survey of Professional Forecasters (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record

VARIABLE_CODES = (
    "RGDP Real GDP; NGDP Nominal GDP; PGDP GDP price index; CPROF Corporate profits after tax; "
    "UNEMP Unemployment rate; EMP Nonfarm payroll employment; INDPROD Industrial production; "
    "HOUSING Housing starts; TBILL 3-month Treasury bill rate; TBOND 10-year Treasury bond yield; "
    "BOND Moody's Aaa yield; BAABOND Moody's Baa yield; RCONSUM Real consumption; RNRESIN Real "
    "nonresidential investment; RRESINV Real residential investment; RFEDGOV Real federal "
    "government; RSLGOV Real state and local government; RCBI Real change in inventories; REXPORT "
    "Real net exports; CPI CPI inflation; CORECPI Core CPI inflation; PCE PCE inflation; COREPCE "
    "Core PCE inflation; RECESS Probability of a decline in real GDP; SPR_TBOND_TBILL, "
    "SPR_BAA_AAA, SPR_BAA_TBOND, SPR_AAA_TBOND yield spreads; CPI5YR, PCE5YR 5-year and CPI10, "
    "PCE10 10-year average inflation; CPI05YF05, PCE05YF05 5-year forward 5-year inflation; "
    "CPI02YF03, PCE02YF03, CPI07YF03, PCE07YF03 3-year forward inflation (from 2026:Q3); RGDP10, "
    "PROD10, STOCK10, BOND10, BILL10 10-year averages of GDP growth, productivity growth, stock "
    "returns, the bond yield and the bill rate; UBAR natural rate of unemployment; "
    "RR1/RR2/RR3_TBILL_<PGDP|CPI|CCPI|PCE|CPCE> real bill rates")


def title(record: Record) -> str | None:
    """"SPF 2025:Q1 Real GDP (RGDP) 2025:Q2"; None for a payload without those fields (the
    registry asks every Source for the title of an empty payload)."""
    p = record.payload
    if not {"survey", "label", "variable", "target_period"} <= p.keys():
        return None
    return f"SPF {p['survey']} {p['label']} ({p['variable']}) {p['target_period']}"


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
                   "Forecasters for U.S. GDP growth, inflation, unemployment, jobs, rates, yield "
                   "spreads, long-run inflation and the probability of a GDP decline: per survey, "
                   "variable and target quarter, year or span, the median and, where printed, "
                   "the growth rate, the payroll gain per month, the mean decline probability "
                   "and, on annual rows, the mean probability bins; each value as the release "
                   "printed it, and the actuals it printed.",
        "fields": {
            "survey": field("string", "Survey quarter, e.g. 2025:Q1 (a new survey is a new "
                            "forecast, not a revision)", fmt="quarter"),
            "variable": field("string", f"Variable code with its label: {VARIABLE_CODES}",
                              fmt="upper"),
            "target_period": field("string", "Forecast target: a quarter (2025:Q2), a year "
                                   "(2026), a span of years (2025-2034) or 'long run' (UBAR)"),
            "horizon": field("string", "quarterly, annual or long-term"),
            "kind": field("string", "forecast, actual_as_printed (the actual the release "
                          "printed) or missing (#N/A in the workbook)"),
            "revision": field("string", "printed (the release) or the date of the erratum that "
                              "changed the value, e.g. 2025-05-16"),
        },
        "time_semantics": "Each survey is visible at the end of its News Release Date (New York); "
                          "a value an erratum changed is a later version at the end of the "
                          "erratum's day.",
        "versions": "replace", "version_fields": ["revision"], "form": "table",
        # A survey prints the actuals it starts from beside its forecasts. Only the forecasts are
        # other people's forecasts, so hiding the forecasts vertical hides them and keeps the
        # actuals; the payload kind tells the two apart. One card per variable and target.
        "vertical": "statistics", "vertical_of": {"forecast": "forecasts"},
        "naming": {"key": ["payload_kind", "variable", "target_period"],
                   "label": "{label}, {target_period}: Philadelphia Fed Survey of Professional "
                            "Forecasters (SPF) {payload_kind}"},
        "table": {"columns": [("survey", "survey"), ("variable", "variable"), ("label", "label"),
                              ("target", "target_period"), ("value", "value"), ("unit", "unit"),
                              ("growth", "growth"), ("avg monthly change", "avg_monthly_change"),
                              ("mean", "mean"), ("probabilities", "probabilities"),
                              ("kind", "kind"), ("revision", "revision"), ("flag", "flag")],
                  "constants": [], "order": ["survey", "variable", "target_period"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
