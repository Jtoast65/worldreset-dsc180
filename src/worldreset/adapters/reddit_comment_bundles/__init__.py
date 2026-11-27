"""Reddit comment bundles (Arctic Shift archive) (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"r/CredibleDefense comments in thread t3_bzxam2, 2019-06-15, piece 1 (7 comments)"; None
    for a payload without subreddit or thread."""
    p = record.payload
    if not p.get("subreddit") or not p.get("thread_id"):
        return None
    label = f"r/{p['subreddit']} comments in thread {p['thread_id']}"
    if p.get("day"):
        label += f", {p['day']}"
    if p.get("piece"):
        label += f", piece {p['piece']}"
    if isinstance(p.get("comment_ids"), list):
        label += f" ({len(p['comment_ids'])} comment{'s' if len(p['comment_ids']) != 1 else ''})"
    return label


SPEC = SourceSpec(
    source_id="reddit-comment-bundles",
    adapter="RedditCommentBundlesAdapter",
    catalog={
        "name": "Reddit comment bundles (Arctic Shift archive)",
        "topics": ["reddit", "discussion", "comments", "social media", "opinion"],
        "purpose": "Comments of selected subreddits as the archive captured them, bundled per thread "
                   "and UTC day in hourly steps, each comment headed by its id, time and what it "
                   "replies to; deleted or removed ones are missing; no scores, votes or authors.",
        "fields": {
            "subreddit": field("string", "Subreddit name without r/, e.g. worldnews", fmt="lower"),
            "thread_id": field("string", "The submission the comments belong to, t3_<id>, e.g. "
                                         "t3_1vbmn0u", fmt="lower"),
            "day": field("string", "UTC day the bundle's comments became visible", fmt="date"),
        },
        "time_semantics": "Visible from the bundle's close: the first hour end of its UTC day at "
                          "which the thread's new comments reach 16,000 characters, else the end "
                          "of the day; it holds only comments visible by then.",
        "versions": None, "form": "documents",
        "vertical": "discussion",
    },
    title=title,
    # The text is the comments in order, each after one header line; a bundle has no title of
    # its own, so its chunks lead with the label above. The thread's page is its URL.
    shape=PayloadShape("text", body_field="text", url_fields=("thread_url",)),
    # Exact BM25 over whole bundles; a Retriever ranking a bundle by its best comment section
    # (MaxP) is planned, not built (README.md).
)
