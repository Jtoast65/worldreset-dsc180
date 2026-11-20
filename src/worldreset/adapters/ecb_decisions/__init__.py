"""ECB monetary policy decisions (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"ECB key interest rates decided 2024-09-12: DFR 3.50%, MRO 3.65%, MLF 3.90%" for a rates
    row; the release's own title and day for a press release."""
    p = record.payload
    # Every Record the Adapter writes has these fields; a Source's title must still answer None
    # for an empty payload (tests/adapters/test_registry.py, sparse payloads).
    if "decision_day" not in p:
        return None
    if record.payload_kind == "key_rates":
        return (f"ECB key interest rates decided {p['decision_day']}: deposit facility (DFR) "
                f"{p['dfr']}%, main refinancing (MRO) {p['mro']}%, marginal lending (MLF) "
                f"{p['mlf']}%")
    return f"ECB press release {p['decision_day']}: {p['title']}"


SPEC = SourceSpec(
    source_id="ecb-decisions",
    adapter="EcbDecisionsAdapter",
    catalog={
        "name": "ECB monetary policy decisions and key interest rates",
        "topics": ["ECB", "European Central Bank", "interest rates", "interest rate decision",
                   "policy rate", "deposit facility rate", "main refinancing rate",
                   "marginal lending rate", "rate hike", "rate cut", "monetary policy", "euro area",
                   "eurozone", "inflation", "central bank", "PEPP", "TLTRO"],
        "purpose": "The ECB Governing Council's monetary policy decision press releases "
                   "(2017 on: every scheduled meeting, plus the PEPP, TLTRO/PELTRO and 2022 ad "
                   "hoc meeting releases), and for each scheduled decision one row of the three "
                   "key ECB interest rates as announced: DFR (deposit facility rate), MRO (main "
                   "refinancing operations rate) and MLF (marginal lending facility rate), the "
                   "change in basis points and the date the new rates take effect.",
        "fields": {
            "decision_day": field("string", "Day of the Governing Council meeting (or of the "
                                  "release) YYYY-MM-DD", fmt="date"),
            "scheduled": field("boolean", "True for a release from a scheduled monetary policy "
                               "meeting; False for an unscheduled one (PEPP 2020-03-18, ad hoc "
                               "meeting 2022-06-15)"),
            "release": field("string", "The release's id from its page name, e.g. mp240912 "
                             "(monetary policy decisions) or pr200318_1 (PEPP)", fmt="lower"),
        },
        "time_semantics": "A scheduled decision and its key rates are visible at 13:45 Frankfurt "
                          "time on the meeting day up to 2022-06-09 and at 14:15 from 2022-07-21; "
                          "the other releases at their own publication time.",
        "versions": None, "form": "documents",
        # A press release is a document; the key rates it announces are measured values.
        "vertical": "documents", "vertical_of": {"key_rates": "statistics"},
        "table_kinds": ["key_rates"], "table_link": "decision_day",
        # Every decision's rates are one measure: its rows are one group, named by their kind.
        "naming": {"key": ["payload_kind"],
                   "label": "ECB key interest rates: deposit facility rate (DFR), main "
                            "refinancing operations rate (MRO), marginal lending "
                            "facility rate (MLF)"},
        "table": {"columns": [("decision day", "decision_day"),
                              ("DFR % (deposit facility rate)", "dfr"),
                              ("MRO % (main refinancing operations rate)", "mro"),
                              ("MLF % (marginal lending facility rate)", "mlf"),
                              ("change bp (as printed)", "change_bp"),
                              ("effective from", "effective_date")],
                  "constants": ["unit", "label"], "order": ["decision_day"]},
    },
    title=title,
    shape=PayloadShape("text", body_field="text", url_fields=("provenance.url",),
                       title_field="title"),
)
