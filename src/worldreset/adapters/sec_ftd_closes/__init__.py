"""SEC fails-to-deliver closing prices (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"AAPL (APPLE INC COM NPV, CUSIP 037833100) close 2022-04-29"; None without CUSIP or date.
    ``.get``: titles are also asked of sparse payloads (the registry test's contract)."""
    p = record.payload
    if not p.get("cusip") or not p.get("price_date"):
        return None
    return f"{p.get('symbol') or '?'} ({p.get('description') or ''}, CUSIP {p['cusip']}) close {p['price_date']}"


SPEC = SourceSpec(
    source_id="sec-ftd-closes",
    adapter="SecFtdClosesAdapter",
    catalog={
        "name": "SEC fails-to-deliver closing prices",
        "topics": ["stock prices", "closing prices", "share price", "stock close", "equities",
                   "stocks", "fails to deliver", "short selling", "settlement fails"],
        "purpose": "Closing share prices of U.S.-traded stocks and ETFs (the close of the NYSE "
                   "session before each settlement date), with the shares that failed to "
                   "deliver, from SEC's half-month files. Sparse: a security appears only on "
                   "days it had fails. Prices are as printed, not split-adjusted; below one "
                   "cent ('.') is a missing value, never 0.",
        "fields": {
            "cusip": field("string", "CUSIP of the security (the key; tickers are reused), e.g. "
                                     "037833100 for Apple Inc.", fmt="upper"),
            "symbol": field("string", "Ticker as SEC printed it that day, e.g. AAPL (label: the "
                                      "description field, e.g. APPLE INC COM NPV)", fmt="upper"),
            "price_date": field("string", "Date of the close YYYY-MM-DD: the NYSE session before "
                                          "the settlement date", fmt="date"),
            "settlement_date": field("string", "Settlement date of the fails YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "A half-month file's rows are visible from the earliest "
                          "Last-Modified sec.gov sent for that file's text (today or in a "
                          "Wayback copy), or from the first archived listing that links the "
                          "file when a listing captured after that still lacked it.",
        "versions": None, "form": "table",
        # Closing prices SEC republishes weeks later with the fails, not prices as they traded:
        # statistics, as EIA's republished crude prices are.
        "vertical": "statistics",
        # One card per security, by CUSIP: a ticker can change or be reused. The label is the
        # security's own name: "fails to deliver" in every label would match every security.
        "naming": {"key": ["cusip"], "label": "{description} ({symbol})"},
        "table": {"columns": [("price_date", "price_date"), ("symbol", "symbol"),
                              ("description", "description"), ("cusip", "cusip"),
                              ("value", "value"), ("quantity_fails", "quantity_fails"),
                              ("settlement_date", "settlement_date"), ("kind", "kind")],
                  "constants": ["unit"], "order": ["price_date", "cusip"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
