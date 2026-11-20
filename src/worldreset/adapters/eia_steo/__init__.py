"""EIA Short-Term Energy Outlook (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"STEO 2025-01: WTIPUUS West Texas Intermediate Spot Average, 2025-06 (forecast)"; a repost
    says so ("STEO 2024-06 repost: ...")."""
    p = record.payload
    if not {"series", "name", "observed_month", "issue_month", "kind", "post"} <= p.keys():   # sparse payloads
        return None
    repost = " repost" if p["post"] == "repost" else ""
    return f"STEO {p['issue_month']}{repost}: {p['series']} {p['name']}, {p['observed_month']} ({p['kind']})"


SPEC = SourceSpec(
    source_id="eia-steo",
    adapter="EiaSteoAdapter",
    catalog={
        "name": "EIA Short-Term Energy Outlook",
        "topics": ["energy forecasts", "oil prices", "natural gas", "electricity", "eia", "outlook"],
        "purpose": "Each monthly Short-Term Energy Outlook's tables (prices, production, "
                   "consumption, inventories by month), history and forecast, as that issue "
                   "printed them.",
        "fields": {
            "series": field("string", "STEO series code as printed, e.g. WTIPUUS (WTI spot price), "
                                      "papr_world (world liquid fuels production)"),
            "observed_month": field("string", "Month the value is for, YYYY-MM", fmt="month"),
            "issue_month": field("string", "STEO issue, YYYY-MM (January 2025 = 2025-01)", fmt="month"),
            "post": field("string", "original (as the issue was released) or repost (the file EIA "
                                    "replaced it with after a correction notice)", fmt="lower"),
            "table": field("string", "Workbook sheets printing the series, e.g. 2tab (energy prices)",
                           match="contains"),
            "kind": field("string", "value (history in that issue) or forecast", fmt="lower"),
        },
        "time_semantics": "Each issue is visible on its release day at 12:15 New York; a repost "
                          "from the time its correction notice states.",
        "versions": "replace", "version_fields": ["issue_month"], "form": "table",
        # An issue prints measured months and projected ones. The projections are EIA's
        # forecasts, so hiding the forecasts vertical hides them and keeps the history; the
        # payload kind tells the two apart, and a series has one card of each.
        "vertical": "statistics", "vertical_of": {"forecast": "forecasts"},
        "naming": {"key": ["payload_kind", "series"], "label": "{name}, STEO {payload_kind}"},
        # The series name is a column, not a constant: a search over several series shows each.
        "table": {"columns": [("month", "observed_month"), ("series", "series"), ("name", "name"),
                              ("value", "value"), ("kind", "kind"), ("issue", "issue_month"),
                              ("post", "post"), ("unit", "unit")],
                  "constants": [], "order": ["series", "observed_month"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
