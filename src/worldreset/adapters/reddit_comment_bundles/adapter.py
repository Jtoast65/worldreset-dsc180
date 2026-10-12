"""Reddit comments bundled per thread and UTC day, from Arctic Shift archive API pages (see
README.md).

The comments of the selected subreddits and UTC days are read as the archive captured them,
under the rules both Reddit Sources share (``worldreset.adapters._reddit``): each comment is
visible from its creation, or from its last edit when the archived text is an edited version;
deleted, removed and later-restored comments are only counted; unusable ones are Gaps. The kept
comments are then bundled by thread and by the UTC day of their Available-at under the hourly
16k rule (``bundles.py``), and each piece of a closed bundle is one Record, visible from the
bundle's close time.

A selection names subreddits and a range of UTC days, or a list of such ``parts``
(``_reddit/selection.py``). Each (subreddit, day) is one stream of API pages saved by
``acquire.py`` as ``comments/<subreddit>/<day>/page-NNNN.json``. A bundle's day is the day its
comments became visible, which for an edited comment can be later than the day it was posted
and read under; a comment that opens on a day the selection does not name for its subreddit
belongs to a bundle this run does not build, so it is only counted
(``extras.opens_outside_selection``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters._reddit import LICENSE_TAG
from worldreset.adapters._reddit.items import REDDIT, ArchivedItem
from worldreset.adapters._reddit.pages import read_streams
from worldreset.adapters._reddit.selection import one_window, read_selection
from worldreset.adapters.reddit_comment_bundles.bundles import (
    CLOSE_AT_CHARS,
    MAX_PIECE_CHARS,
    Piece,
    bundle_comments,
)
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "reddit-comment-bundles"
ARCHETYPE = "text_documents"
# Raise it whenever a parsing, time or bundle rule changes.
ADAPTER_VERSION = "reddit-comment-bundles-arctic-shift-v1"
KIND = "comment"
PAYLOAD_KIND = "comment_bundle"
RULE = "hourly-16k"              # the bundle rule's name: every Record's vintage_key
# Every key a bundle's payload holds; nothing about a comment's author or score is among them.
BUNDLE_KEYS = frozenset({"subreddit", "thread_id", "day", "piece", "comment_ids",
                         "first_comment_at", "last_comment_at", "thread_url", "text"})


class RedditCommentBundlesAdapter:
    """Read the selected subreddit-days' comment pages and emit one Record per bundle piece."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.streams = read_selection(self.selection)
        self.days = sorted({day for day, _ in self.streams})

    def run(self, *, run_id: str) -> AdapterRun:
        # How many bundles a day makes is unknown until its pages are read: no expected count.
        # The discovery cursor is the last selected day; the next discovery starts after it.
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.days[-1].isoformat())
        if one_window(self.streams):
            recorder.window({day.isoformat(): end_of_day(day, "UTC") for day in self.days})
        items, tally = read_streams(recorder, KIND, self.streams)
        comments = _after_their_parents(recorder, items)
        selected = {(subreddit.lower(), day) for day, subreddit in self.streams}
        bundled: list[ArchivedItem] = []
        outside: list[ArchivedItem] = []
        for comment in comments:
            opens = (comment.payload["subreddit"].lower(), comment.available_at.date())
            (bundled if opens in selected else outside).append(comment)
            if comment.payload["edited_at"]:
                tally.edited.add(comment.fullname)
        pieces = bundle_comments(bundled)
        for piece in pieces:
            recorder.record(bundle_record(piece))
        # A bundle cut into pieces is one close: count each (thread, day, close time) once.
        closes = {(piece.thread_id, piece.day, piece.closes_at, piece.at_day_end) for piece in pieces}
        at_day_end = sum(1 for close in closes if close[3])
        return recorder.finish(extras={
            **tally.extras(), "comments_bundled": len(bundled),
            "opens_outside_selection": len(outside),
            "bundles_closed": {"at_hour_end": len(closes) - at_day_end, "at_day_end": at_day_end},
            "bundle_rule": {"name": RULE, "close_at_chars": CLOSE_AT_CHARS,
                            "max_piece_chars": MAX_PIECE_CHARS},
        })


def _after_their_parents(recorder: RunRecorder, comments: list[ArchivedItem]) -> list[ArchivedItem]:
    """The comments not dated before the comment they reply to, when that comment is in the run.
    A reply cannot predate what it replies to: such a pair means the archive's times are wrong,
    so the reply is a Gap. (This Source reads no submissions, so a thread's own time is not
    checked.)"""
    created = {comment.fullname: comment.created_at for comment in comments}
    kept: list[ArchivedItem] = []
    for comment in comments:
        parent = created.get(comment.payload["parent_id"])
        if parent is not None and parent > comment.created_at:
            recorder.raw_only_row(comment.fullname, "created_before_its_parent",
                                  period=comment.created_at.date().isoformat())
            continue
        kept.append(comment)
    return kept


def bundle_record(piece: Piece) -> Record:
    """One piece of one closed bundle as its Record, visible from the bundle's close time."""
    first, last = piece.comments[0], piece.comments[-1]
    subreddit = first.payload["subreddit"]
    key = f"{piece.thread_id}:{piece.day.isoformat()}:{piece.number}"
    # The pages its comments were read from, each once, in the order first used.
    pages = list(dict.fromkeys(comment.capture for comment in piece.comments))
    closed = "end of its UTC day" if piece.at_day_end else "hour end, holding 16,000 characters or more"
    count = f"{len(piece.comments)} comment{'s' if len(piece.comments) != 1 else ''}"
    # The close time follows from its comments' own times (each created_utc, or an edit time
    # within [created_utc, retrieved_on]) under the rule; the pages hold those times.
    reference = (f"bundle close time under the hourly 16k rule ({closed}): "
                 f"{piece.closes_at.isoformat()}; its {count} open "
                 f"{first.available_at.isoformat()} .. {last.available_at.isoformat()} "
                 f"(created_utc, or edited within [created_utc, retrieved_on]) in "
                 + " ".join(page.url for page in pages))
    return Record(
        record_id=f"{SOURCE_ID}:{key}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=key, vintage_key=RULE, native_order=None, available_at=piece.closes_at,
        availability=AvailabilityEvidence("exact", "source_declared_time", reference),
        payload_kind=PAYLOAD_KIND,
        payload={"subreddit": subreddit, "thread_id": piece.thread_id, "day": piece.day.isoformat(),
                 "piece": piece.number,
                 "comment_ids": [comment.fullname for comment in piece.comments],
                 "first_comment_at": first.available_at.isoformat(),
                 "last_comment_at": last.available_at.isoformat(),
                 "thread_url": f"{REDDIT}/r/{subreddit}/comments/{piece.thread_id[3:]}/",
                 "text": piece.text},
        provenance={"pages": [page.as_provenance() for page in pages]},
        license_tag=LICENSE_TAG,
    )
