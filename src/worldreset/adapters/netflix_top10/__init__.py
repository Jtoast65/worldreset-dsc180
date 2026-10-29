"""Netflix weekly Top 10 (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The show, its week and list, e.g. "Bloodshot (2021-10-31 Films (English) #8 Global)"."""
    payload = record.payload
    name = payload.get("show_title")
    if not name:
        return None
    return (f"{name} ({payload.get('week')} {payload.get('category')} "
            f"#{payload.get('weekly_rank')} {payload.get('country')})")


SPEC = SourceSpec(
    source_id="netflix-top10",
    adapter="NetflixTop10Adapter",
    catalog={
        "name": "Netflix weekly Top 10",
        "topics": ["Netflix", "streaming", "top 10", "television", "film"],
        "purpose": "Netflix's weekly Top 10, global and by country, as of the latest snapshot "
                   "visible. A row keeps the values of the snapshot in since; until shows the "
                   "table from an earlier snapshot. The show title is the row's text.",
        "fields": {
            "week": field("string", "Week-ending Sunday (YYYY-MM-DD)", fmt="date"),
            "category": field("string", "Netflix list, e.g. Films (English)"),
            "weekly_rank": field("integer", "Rank on that list, 1-10"),
            "country": field("string", "Global, or the country's ISO code"),
            "show_title": field("string", "Title as the table prints it", match="contains"),
            "hours_viewed": field("integer", "Weekly hours viewed, when the column exists"),
            "views": field("integer", "Weekly views; null before the week of 2023-06-18"),
            "since": field("datetime", "Snapshot whose values this version holds"),
            "revised_not_first_print": field(
                "boolean", "True when the copy this version came from was taken more than a "
                "day after the Tuesday the week would have opened"),
        },
        "time_semantics": "The first version of a week opens at the end of the Tuesday after "
                          "that week in America/Los_Angeles, or at the end of 2021-11-16 when "
                          "the week was only published at the site launch. A later copy that "
                          "changes the row opens at that capture. A late week, or a week in "
                          "2025-26, waits for the first Top 10 page that shows it when one is "
                          "in the selection.",
        "versions": "replace",
        "version_fields": ["since"],
        "form": "table",
        "table": {
            "columns": [("week", "week"), ("list", "category"), ("rank", "weekly_rank"),
                        ("country", "country"), ("title", "show_title"),
                        ("hours", "hours_viewed"), ("views", "views"), ("since", "since"),
                        ("revised", "revised_not_first_print")],
            "constants": [],
            "order": ["week", "country", "category", "weekly_rank"],
        },
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="show_title"),
)
