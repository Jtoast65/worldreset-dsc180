"""EIA Weekly Petroleum Status Report tables (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"WPSR table 1, Crude Oil, issue 2025-12-31 (week ending 2025-12-26)"."""
    p = record.payload
    if not p.get("table") or not p.get("line") or not p.get("issue_date"):
        return None
    week = f" (week ending {p['week_ending']})" if p.get("week_ending") else ""
    return f"WPSR table {p['table']}, {p['line']}, issue {p['issue_date']}{week}"


SPEC = SourceSpec(
    source_id="eia-wpsr",
    adapter="EiaWpsrAdapter",
    catalog={
        "name": "EIA Weekly Petroleum Status Report tables",
        "topics": ["crude oil", "petroleum", "inventories", "stocks", "refining", "energy", "eia"],
        "purpose": "Every row of the 14 tables of each weekly issue (U.S. petroleum balance, "
                   "stocks, production, imports, refinery inputs, prices) as printed, with its "
                   "current-week, prior-week and year-ago columns.",
        "fields": {
            "table": field("integer", "WPSR table number, 1-14 (1: U.S. petroleum balance sheet, "
                                      "4: stocks of crude oil and products)"),
            "line": field("string", "Row label as printed, e.g. 'Crude Oil' or "
                                    "'Crude Oil Production | Domestic Production'", match="contains"),
            "issue_date": field("string", "Release day of the issue YYYY-MM-DD", fmt="date"),
            "week_ending": field("string", "The issue's current week (its Friday) YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "Each issue is visible at its scheduled release, Wednesday 10:30 New "
                          "York unless the schedule lists another day and time; off-schedule "
                          "issues at the end of their release day.",
        "versions": "replace", "version_fields": ["issue_date"], "form": "table",
        "table": {"columns": [("issue_date", "issue_date"), ("week_ending", "week_ending"),
                              ("table", "table"), ("line", "line"), ("current", "current"),
                              ("prior", "prior"), ("header", "header"), ("values", "values")],
                  "constants": [], "order": ["table", "line"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
