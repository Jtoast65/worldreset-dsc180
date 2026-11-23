"""EIA Weekly Petroleum Status Report tables (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"WPSR table 4, Commercial (Excluding SPR) | Cushing, issue 2025-12-31 (week ending
    2025-12-26)"; None for a sparse payload, which every Source's title must allow."""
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
        "purpose": "Every row of the tables of each weekly issue (U.S. petroleum balance, "
                   "stocks, production, imports, refinery inputs, prices) as printed, with its "
                   "current-week, prior-week and year-ago columns.",
        "fields": {
            "table": field("string", "WPSR table as the issue numbers it: '1' to '9', '5A', '11' to "
                                     "'14' (1: U.S. petroleum balance sheet, 4: stocks of crude oil "
                                     "and products, 5A: gasoline stocks by sub-PADD; 10 is "
                                     "discontinued)"),
            "line": field("string", "Row label under the rows it breaks down, e.g. 'Crude Oil', "
                                    "'Distillate Fuel Oil | East Coast (PADD 1)' or "
                                    "'Crude Oil Production | Domestic Production'", match="contains"),
            "issue_date": field("string", "Release day of the issue YYYY-MM-DD", fmt="date"),
            "week_ending": field("string", "The issue's current week (its Friday) YYYY-MM-DD", fmt="date"),
        },
        "time_semantics": "Each issue is visible at its scheduled release, Wednesday 10:30 New "
                          "York unless the schedule lists another day and time; off-schedule "
                          "issues at the end of their release day.",
        "versions": "replace", "version_fields": ["issue_date"], "form": "table",
        # One card per printed row of a table; the same row label recurs across tables
        # ("Crude Oil" in 1, 4 and 9), so the table is part of the key and of the name.
        "vertical": "statistics",
        "naming": {"key": ["table", "line"], "label": "{line}, WPSR table {table}"},
        "table": {"columns": [("issue_date", "issue_date"), ("week_ending", "week_ending"),
                              ("table", "table"), ("line", "line"), ("current", "current"),
                              ("prior", "prior"), ("header", "header"), ("values", "values")],
                  "constants": [], "order": ["table", "line"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
