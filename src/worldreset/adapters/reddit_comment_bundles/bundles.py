"""The hourly 16k rule: how a thread's comments of one UTC day become bundles, and bundles Records.

Comments are grouped by thread (the comment's ``link_id``) and the UTC day of their Available-at
(an edited comment by its edit time). Each (thread, day) has one open bundle. At the end of each
hour h = 1..23 of the day, t_h = day start + h hours, the open bundle holds the comments with
Available-at before t_h not yet emitted, and closes at t_h if its text holds at least
``CLOSE_AT_CHARS`` (16,000) characters. Whatever is still open closes at the end of the UTC day
(23:59:59.999999). A closed bundle longer than ``MAX_PIECE_CHARS`` (32,000) is cut into
consecutive pieces of at most that many characters made of whole comments; a single comment
longer than that is a piece alone. Each piece is one Record, visible from its bundle's close time.

Why it is causal: whether the bundle closes at t_h and what it holds depend only on comments
available before t_h, and every piece's text is made of those comments alone, so removing every
comment available after a time T changes no piece that closes at or before T, nor its number
(pieces are numbered in close order). No text is lost and nothing is chosen by score: every
comment of the day is in exactly one piece, in Available-at order (ties by fullname).

The rule and its sizes are those of the 2026-10-10 pilot (``.scratch/reddit-source/pilot-bundles.md``,
local). What they cost is lateness, never an early reveal: a busy thread's comments become visible
in hourly steps, a quiet thread's at the end of their day, never past the day they opened on.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from worldreset.adapters._reddit.items import ArchivedItem
from worldreset.core.time_rules import end_of_day

CLOSE_AT_CHARS = 16_000          # an open bundle closes at the first hour end it holds this many
MAX_PIECE_CHARS = 32_000         # a closed bundle longer than this is cut into pieces
SEPARATOR = "\n\n"               # between two comments of one piece


@dataclass(frozen=True)
class Piece:
    """One piece of one closed bundle: the comments it holds and the text a Record carries."""

    thread_id: str                          # t3_<id>
    day: date                               # the UTC day of its comments' Available-at
    number: int                             # 1, 2, ... in close order within its thread and day
    closes_at: datetime                     # its bundle's close time: the Record's Available-at
    at_day_end: bool                        # closed at the end of the day, not at an hour end
    comments: tuple[ArchivedItem, ...]      # in Available-at order
    text: str


def header(comment: ArchivedItem) -> str:
    """The line before a comment's text, e.g. ``[t1_abc · 2026-08-01 14:03:07 UTC · reply to
    t1_xyz]``: its fullname, when it became visible (an edited one says when it was posted) and
    what it replies to (``t3_...`` for a top-level comment). Nothing about the author."""
    parts = [comment.fullname, _clock(comment.available_at)]
    if comment.payload["edited_at"]:
        parts.append(f"edited, posted {_clock(comment.created_at)}")
    parts.append(f"reply to {comment.payload['parent_id']}")
    return "[" + " · ".join(parts) + "]"


def block(comment: ArchivedItem) -> str:
    """One comment as a piece's text holds it: its header line, then its text unchanged."""
    return f"{header(comment)}\n{comment.payload['text']}"


def bundle_comments(comments: Iterable[ArchivedItem]) -> list[Piece]:
    """Every piece the rule makes of these comments, by close time, then thread and number."""
    groups: dict[tuple[str, date], list[ArchivedItem]] = {}
    for comment in comments:
        key = (f"t3_{comment.payload['thread_id']}", comment.available_at.date())   # UTC day
        groups.setdefault(key, []).append(comment)
    pieces: list[Piece] = []
    for (thread, day), members in groups.items():
        members.sort(key=lambda comment: (comment.available_at, comment.fullname))
        pieces += _bundle_day(thread, day, members)
    return sorted(pieces, key=lambda piece: (piece.closes_at, piece.thread_id, piece.number))


def _bundle_day(thread: str, day: date, comments: list[ArchivedItem]) -> list[Piece]:
    """The pieces of one thread's comments of one UTC day, ``comments`` in Available-at order."""
    blocks = [block(comment) for comment in comments]
    start = datetime.combine(day, time(), UTC)
    closes: list[tuple[datetime, bool, list[int]]] = []       # (close time, at day end, comments)
    held: list[int] = []                                      # the open bundle, by position
    size = 0                                                  # characters of its text
    position = 0
    for hour in range(1, 24):
        ends = start + timedelta(hours=hour)
        while position < len(comments) and comments[position].available_at < ends:
            size += len(blocks[position]) + (len(SEPARATOR) if held else 0)
            held.append(position)
            position += 1
        if held and size >= CLOSE_AT_CHARS:
            closes.append((ends, False, held))
            held, size = [], 0
    held += range(position, len(comments))                     # the rest of the day
    if held:
        closes.append((end_of_day(day, "UTC"), True, held))
    pieces: list[Piece] = []
    for closes_at, at_day_end, members in closes:
        for cut in _cut(members, blocks):
            pieces.append(Piece(thread, day, len(pieces) + 1, closes_at, at_day_end,
                                tuple(comments[index] for index in cut),
                                SEPARATOR.join(blocks[index] for index in cut)))
    return pieces


def _cut(members: list[int], blocks: list[str]) -> list[list[int]]:
    """A closed bundle as consecutive pieces of whole comments, each at most ``MAX_PIECE_CHARS``
    characters, filled in order; a comment longer than that alone is a piece of its own."""
    pieces: list[list[int]] = []
    current: list[int] = []
    length = 0
    for index in members:
        size = len(blocks[index])
        if current and length + len(SEPARATOR) + size > MAX_PIECE_CHARS:
            pieces.append(current)
            current, length = [], 0
        length += size + (len(SEPARATOR) if current else 0)
        current.append(index)
    if current:
        pieces.append(current)
    return pieces


def _clock(instant: datetime) -> str:
    return instant.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
