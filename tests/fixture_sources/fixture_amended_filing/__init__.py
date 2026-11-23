"""Fixture Source (tests only): HTML filings and the amendments that supplement them.

One Record per filing's primary HTML document. An amendment is a version that supplements the
original (``amend``): both are shown, each labelled with the other. Documents open at their
first section rather than at a cover page (``cover_page``). ``cik`` is an integer filter,
``company`` matches any part of the name, ``form`` is upper-cased and ``report_period_end`` is
a date. No test runs an Adapter for it, so it has no ``adapter.py``. See ``tests/fixture_sources``.
"""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    # The company name is the one this filing itself gives (payload["company"]).
    filer = f"{p['company']} (CIK {p.get('cik')})" if p.get("company") else f"CIK {p.get('cik')}"
    return f"{filer} {p.get('form', 'filing')} for period {p.get('report_period_end', '?')}"


SPEC = SourceSpec(
    source_id="fixture-amended-filing",
    adapter="FixtureAmendedFilingAdapter",
    catalog={
        "name": "Fixture company filings and amendments (tests only)",
        "topics": ["fixture", "filing", "amendment", "registrant"],
        "purpose": "Primary filing documents; an amendment (/A) is shown next to the filing it amends.",
        "fields": {"cik": field("integer", "Company CIK number"),
                   "company": field("string", "Company name as filed (any part, any case)",
                                    match="contains"),
                   "form": field("string", "Form, e.g. 10-K or 10-K/A", fmt="upper"),
                   "report_period_end": field("string", "Report period end YYYY-MM-DD", fmt="date"),
                   "accession": field("string", "Accession number"),
                   "amendment_of": field("string", "Accession of the amended filing")},
        "time_semantics": "Visible at acceptance.",
        "versions": "amend", "form": "documents", "cover_page": True,
        "vertical": "documents",
    },
    title=title,
    shape=PayloadShape("html", body_field="primary_html", url_fields=("primary_url",)),
)
