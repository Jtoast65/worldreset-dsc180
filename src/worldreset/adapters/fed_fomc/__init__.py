"""FOMC statements, Implementation Notes, projections and minutes (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"Federal funds target range after the FOMC meeting of 2022-06-15: 1.5-1.75% (raise, +75
    bp)" for a target range row; the document's own title for a document."""
    p = record.payload
    if "meeting" not in p:
        return None
    if record.payload_kind == "target_range":
        change = "" if p.get("change_bp") is None else f", {p['change_bp']:+d} bp"
        action = p.get("action") or "decision"
        return (f"Federal funds target range after the FOMC meeting of {p['meeting']}: "
                f"{p['lower']}-{p['upper']}% ({action}{change})")
    return p.get("title")


SPEC = SourceSpec(
    source_id="fed-fomc",
    adapter="FedFomcAdapter",
    catalog={
        "name": "FOMC statements, Implementation Notes, projections and minutes",
        "topics": ["Federal Reserve", "Fed", "FOMC", "Federal Open Market Committee",
                   "interest rates", "monetary policy", "rate decision", "rate hike", "rate cut",
                   "federal funds rate", "target range", "IORB", "IOER", "reverse repo",
                   "dot plot", "Summary of Economic Projections", "SEP", "minutes",
                   "central bank", "inflation"],
        "purpose": "Every FOMC policy statement from 2017-02 (79 scheduled and unscheduled "
                   "meetings, plus the 2019-10-11 statement), the Implementation Note each one "
                   "links to, the Summary of Economic Projections (projection tables and dot plot; "
                   "2017-2020 also the full projections released with the minutes), the minutes, "
                   "and for each statement one row of the federal funds target range, the "
                   "interest rate on reserve balances and the overnight reverse repo rate.",
        "fields": {
            "meeting": field("string", "Last day of the FOMC meeting YYYY-MM-DD (2019-10-04 "
                             "for the statement of 2019-10-11)", fmt="date"),
            "doc_type": field("string", "statement, implementation_note, sep, minutes or "
                              "target_range", fmt="lower"),
            "scheduled": field("boolean", "False for the unscheduled meetings of 2019-10-04, "
                               "2020-03-03, 2020-03-15 and 2020-03-23"),
            "print": field("string", "first_print, or revised_YYYY-MM-DD for a page the Board "
                           "changed after its release (its Last Update)"),
        },
        "time_semantics": "A document opens at the time the Board's press-release listing "
                          "gives its release (New York; 2:00 p.m. for scheduled meetings, 17:00 "
                          "on Sunday 2020-03-15); a page edited later is a new print at the end "
                          "of its Last Update day.",
        "versions": "replace", "version_fields": ["print"],
        "form": "documents",
        "vertical": "documents", "vertical_of": {"target_range": "statistics"},
        "table_kinds": ["target_range"], "table_link": "meeting",
        "naming": {"key": ["payload_kind"], "label": "Federal funds target range"},
        "table": {"columns": [("meeting", "meeting"), ("lower %", "lower"), ("upper %", "upper"),
                              ("action", "action"), ("change bp", "change_bp"),
                              ("reserve rate %", "reserve_rate"),
                              ("reserve rate (IOER/IORB)", "reserve_rate_name"),
                              ("ON RRP %", "on_rrp_rate")],
                  "constants": ["unit", "label"], "order": ["meeting"]},
    },
    title=title,
    shape=PayloadShape("text", body_field="text", url_fields=("url", "provenance.url"),
                       title_field="title"),
)
