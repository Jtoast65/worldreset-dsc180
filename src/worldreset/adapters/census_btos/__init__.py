"""Census Business Trends and Outlook Survey, AI questions (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"BTOS 202520, US: In the last two weeks, did this business use Artificial Intelligence
    (AI) ... - Yes: 10.0%" (None for a payload without its keys)."""
    p = record.payload
    if not p.get("question") or not p.get("period") or not p.get("geography"):
        return None
    value = p.get("estimate_printed") or "no value"
    return f"BTOS {p['period']}, {p['geography']}: {p['question']} - {p['answer']}: {value}"


SPEC = SourceSpec(
    source_id="census-btos",
    adapter="CensusBtosAdapter",
    catalog={
        "name": "Census Business Trends and Outlook Survey (BTOS), AI questions",
        "topics": ["Census", "Census Bureau", "Business Trends and Outlook Survey", "BTOS",
                   "AI use", "artificial intelligence", "AI adoption", "generative AI",
                   "businesses", "survey", "employment effects of AI"],
        "purpose": "The share of U.S. businesses answering each BTOS question about artificial "
                   "intelligence, every two-week period from 202319 (September 2023), nationally "
                   "and by sector and state, with standard errors: the original wording (\"in "
                   "producing goods or services\", to 202520) and the updated wording (\"in any of "
                   "its business functions\", from 202524) as separate questions, and the 2026 AI "
                   "supplement (202524-202603).",
        "fields": {
            "period": field("string", "Two-week survey period YYYYPP (smpdt: ISO week year and "
                            "fortnight 01-26), or 202524-202603 for the supplement"),
            "geography": field("string", "US, a state code (AK) or a NAICS sector (11, XX = "
                               "multi-sector companies)", fmt="upper"),
            "question": field("string", "The question as first printed for the period"),
            "answer": field("string", "The answer as printed (Yes, No, Do not know, Increased, ...)"),
        },
        "time_semantics": "A period opens at the end of its Publication Date in New York (202319 "
                          "and 202320 at the end of 2023-10-26, when the AI rows were first "
                          "published), or at the first capture holding it when a capture taken "
                          "after that day lacks it.",
        "versions": None,
        "form": "table",
        "vertical": "statistics",
        "naming": {"key": ["question", "geography"], "label": "{question}"},
        "table": {"columns": [("period", "period"), ("geography", "geography"),
                              ("answer", "answer"), ("estimate %", "estimate"),
                              ("standard error", "standard_error"), ("wording", "wording"),
                              ("published", "publication_date")],
                  "constants": ["unit", "question"],
                  "order": ["question", "geography", "answer", "period"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
