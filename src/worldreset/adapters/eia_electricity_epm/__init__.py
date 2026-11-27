"""EIA Electric Power Monthly (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"EPM 2026-10 Table 5.6.A: California | Residential / August 2026"."""
    p = record.payload
    if not p.get("table") or not p.get("row") or not p.get("issue_month"):
        return None
    column = f" | {p['column']}" if p.get("column") else ""
    return f"EPM {p['issue_month']} Table {p['table']}: {p['row']}{column}"


SPEC = SourceSpec(
    source_id="eia-electricity-epm",
    adapter="EiaElectricityEpmAdapter",
    catalog={
        "name": "EIA Electric Power Monthly",
        "topics": ["electricity", "power prices", "electricity sales", "generation", "capacity",
                   "power plants", "eia"],
        "purpose": "Each monthly Electric Power Monthly issue's tables as printed: retail prices "
                   "(5.3, 5.6.A/B), sales (5.4.A/B) by state and sector, net generation by source "
                   "(1.1), and capacity, additions and retirements of generating units (6.x). "
                   "A search shows each value as of the latest issue visible; planned units an "
                   "issue no longer lists are gone from that issue on.",
        "fields": {
            "table": field("string", "EPM table, e.g. 5.6.A (average retail price by state)"),
            "row": field("string", "Row label, e.g. 'California' or 'Year 2026 | July'", match="contains"),
            "column": field("string", "Column label, e.g. 'Residential / July 2026'", match="contains"),
            "observed_month": field("string", "Month the value is for, YYYY-MM; for a year-to-date or "
                                    "rolling window, its last month", fmt="month"),
            "issue_month": field("string", "Month of the issue (its archive name), YYYY-MM", fmt="month"),
        },
        "time_semantics": "Each issue is visible at the end of its release day in New York, the "
                          "day the EPM page states for it; a table EIA rewrote later opens at the end "
                          "of the day it was rewritten.",
        "versions": "replace", "version_fields": ["issue_month"], "form": "table",
        # No naming: the tables put the period in the row (5.3) or in the column (5.6.A), so no
        # one set of fields picks a measure across them. Its rows are found by naming the Source.
        "vertical": "statistics",
        "table": {"columns": [("row", "row"), ("column", "column"), ("value", "value"),
                              ("month", "observed_month"), ("issue", "issue_month")],
                  "constants": ["table", "table_title"], "order": ["table", "row", "column"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
