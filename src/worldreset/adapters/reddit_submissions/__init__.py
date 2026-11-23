"""Reddit submissions (Arctic Shift archive) (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"r/worldnews submission 1vonwpc: <title>"; None for a payload without subreddit or id."""
    p = record.payload
    if not p.get("subreddit") or not p.get("id"):
        return None
    label = f"r/{p['subreddit']} submission {p['id']}"
    return f"{label}: {p['title']}" if p.get("title") else label


SPEC = SourceSpec(
    source_id="reddit-submissions",
    adapter="RedditSubmissionsAdapter",
    catalog={
        "name": "Reddit submissions (Arctic Shift archive)",
        "topics": ["reddit", "discussion", "social media", "news", "opinion"],
        "purpose": "Posts of selected subreddits (titles, links and self-post text) as the archive "
                   "captured them, each visible from its creation or last edit; deleted or removed "
                   "ones are missing; no scores, votes or authors.",
        "fields": {
            "subreddit": field("string", "Subreddit name without r/, e.g. worldnews", fmt="lower"),
            "id": field("string", "Reddit's base-36 id of the submission, e.g. 1vonwpc", fmt="lower"),
            "domain": field("string", "Site a link submission points to, e.g. apnews.com; "
                                      "self.<subreddit> for a self post", fmt="lower"),
            "edited_at": field("datetime", "When the archived text was last edited; empty when "
                                           "it was archived as posted"),
        },
        "time_semantics": "Visible from its creation time, or from its last edit when the archived "
                          "text is an edited version.",
        "versions": "replace", "version_fields": ["edited_at"], "form": "documents",
        "vertical": "discussion",
    },
    title=title,
    # A submission's title leads its chunks; a link submission has no text of its own.
    shape=PayloadShape("text", body_field="text", title_field="title",
                       url_fields=("permalink_url",)),
)
