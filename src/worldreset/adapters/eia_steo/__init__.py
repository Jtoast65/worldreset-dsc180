"""EIA Short-Term Energy Outlook (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"STEO 2025-01: WTIPUUS West Texas Intermediate Spot Average, 2025-06 (forecast)"."""
    p = record.payload
    if not p.get("series") or not p.get("month") or not p.get("issue_month"):
        return None
    return (f"STEO {p['issue_month']}: {p['series']} {p.get('name') or ''}, {p['month']}"
            f" ({p.get('kind') or 'value'})")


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
            "series": field("string", "STEO series code, e.g. WTIPUUS (WTI spot price)", fmt="upper"),
            "month": field("string", "Month the value is for, YYYY-MM", fmt="month"),
            "issue_month": field("string", "STEO issue, YYYY-MM (January 2025 = 2025-01)", fmt="month"),
            "table": field("string", "Workbook sheet, e.g. 2tab (energy prices)", fmt="lower"),
            "kind": field("string", "value (history in that issue) or forecast", fmt="lower"),
        },
        "time_semantics": "Each issue is visible on its release day at 12:15 New York; a reposted "
                          "issue at the end of its correction notice's day.",
        "versions": "replace", "version_fields": ["issue_month"], "form": "table",
        "table": {"columns": [("month", "month"), ("series", "series"), ("value", "value"),
                              ("kind", "kind"), ("issue", "issue_month"), ("unit", "unit")],
                  "constants": ["name"], "order": ["series", "month"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
