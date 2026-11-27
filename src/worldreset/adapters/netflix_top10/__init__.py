"""Netflix weekly Top 10 (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """The show, its week and list, e.g. "Bloodshot (2021-10-31 Films (English) #8 Global)"."""
    payload = record.payload
    # Every Record of this Source is a row; the registry's contract also hands title an empty
    # payload (tests/adapters/test_registry.py), which has no label.
    if "show_title" not in payload:
        return None
    return (f"{payload['show_title']} ({payload['week']} {payload['category']} "
            f"#{payload['weekly_rank']} {payload['country']})")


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
            "category": field("string", "Netflix list: Films (English), Films (Non-English), TV (English) "
                                        "or TV (Non-English) for Global; Films or TV for a country"),
            "weekly_rank": field("integer", "Rank on that list, 1-10"),
            "country": field("string", "Global, or the country's ISO 3166 alpha-2 code"),
            "show_title": field("string", "Title as the table prints it", match="contains"),
            "season_title": field("string", "Season as the table prints it, e.g. Squid Game: Season 1; "
                                            "null for a film", match="contains"),
            "hours_viewed": field("integer", "Weekly hours viewed; Global lists only", unit="hours"),
            "views": field("integer", "Weekly views; Global lists from the week of 2023-06-18, null before"),
            "since": field("datetime", "Capture time of the snapshot whose values this version holds"),
            "revised_not_first_print": field(
                "boolean", "True when the file this version's values come from was written more than "
                "a day after the week was first published, so its values may be revised ones"),
        },
        "time_semantics": "A week's rows first open at the end of the Tuesday after the week in "
                          "America/Los_Angeles, or at the end of 2021-11-16 for the weeks the site "
                          "launch published, with the values of the earliest snapshot holding them. "
                          "A later snapshot that changes a row is a new version, open from that "
                          "snapshot's capture.",
        "versions": "replace",
        "version_fields": ["since"],
        "form": "table",
        "vertical": "records",
        # One card per show, its latest weeks on any list: a show is what a question names.
        # The label is the show's name alone: a search matches query words contained in a
        # name, so "Netflix" in every label would match every show.
        "naming": {"key": ["show_title"], "label": "{show_title}"},
        "table": {
            "columns": [("week", "week"), ("list", "category"), ("rank", "weekly_rank"),
                        ("country", "country"), ("title", "show_title"), ("season", "season_title"),
                        ("hours", "hours_viewed"), ("views", "views"), ("since", "since"),
                        ("revised", "revised_not_first_print")],
            "constants": [],
            "order": ["week", "country", "category", "weekly_rank"],
        },
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",), title_field="show_title"),
)
