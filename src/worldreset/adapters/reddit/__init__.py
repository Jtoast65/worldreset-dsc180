"""Reddit submissions and comments (Arctic Shift archive) (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"r/worldnews submission 1vonwpc: <title>" or "r/CredibleDefense comment p3r8x9x in
    thread 1vo326i"; None for a payload without subreddit or kind."""
    p = record.payload
    if not p.get("subreddit") or not p.get("kind"):
        return None
    label = f"r/{p['subreddit']} {p['kind']} {p.get('id')}"
    if p.get("title"):
        return f"{label}: {p['title']}"
    if p.get("thread_id") and p.get("thread_id") != p.get("id"):
        return f"{label} in thread {p['thread_id']}"
    return label


SPEC = SourceSpec(
    source_id="reddit",
    adapter="RedditAdapter",
    catalog={
        "name": "Reddit submissions and comments (Arctic Shift archive)",
        "topics": ["reddit", "discussion", "comments", "social media", "news", "opinion"],
        "purpose": "Posts and comments of selected subreddits as the archive captured them, each "
                   "visible from its creation or last edit; deleted or removed ones are missing; no "
                   "scores, votes or authors.",
        "fields": {
            "subreddit": field("string", "Subreddit name without r/, e.g. worldnews", fmt="lower"),
            "kind": field("string", "submission or comment", fmt="lower"),
            "id": field("string", "Reddit's base-36 id of the submission or comment", fmt="lower"),
            "thread_id": field("string", "Id of the submission a comment belongs to (a "
                                         "submission's own id)", fmt="lower"),
            "parent_id": field("string", "What a comment replies to: t3_<submission id> or "
                                         "t1_<comment id>", fmt="lower"),
            "domain": field("string", "Site a link submission points to, e.g. apnews.com", fmt="lower"),
            "edited_at": field("datetime", "When the archived text was last edited; empty when "
                                           "it was archived as posted"),
        },
        "time_semantics": "Visible from its creation time, or from its last edit when the archived "
                          "text is an edited version.",
        "versions": "replace", "version_fields": ["edited_at"], "form": "documents",
    },
    title=title,
    # A submission's title leads its chunks; a link submission has no text of its own.
    shape=PayloadShape("text", body_field="text", title_field="title",
                       url_fields=("permalink_url",)),
)
