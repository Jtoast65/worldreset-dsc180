"""One archived Reddit submission or comment: its time rule, the gone rules and its payload.

Reddit's ``edited`` field says which version the captured text is: ``false``, the text as posted,
visible from ``created_utc``; an epoch, the version after that edit, visible from the edit time,
which must lie between ``created_utc`` and the archive's ``retrieved_on``; ``true`` with no time,
a Gap. This holds however late the archive captured an item (within minutes of posting since
2023-07 for comments and 2023-11 for submissions, weeks to years late before): a late capture
misses what was deleted meanwhile but never moves a kept item's time. An item deleted or removed
at that capture gives no Record, nor does one whose text the archive restored at its second
fetch, about 36 h later (``_meta.was_initially_deleted``): when that text became public is not
recorded. Nothing that changes after posting (score, comment count, flair, awards, moderation
state) and nothing about the author reaches a payload: it is built from an allowlist
(``PAYLOAD_KEYS``), and ``retrieved_on`` is read only to bound an edit time.

``parse_item`` turns one item of a page into an ``ArchivedItem``; each Source makes its Records
from those (``reddit_submissions``: one per submission; ``reddit_comment_bundles``: comments
bundled per thread and UTC day).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from html import unescape
from typing import Any

from worldreset.adapters.capture import CapturedArtifact

PREFIXES = {"submission": "t3", "comment": "t1"}                    # kind -> Reddit fullname prefix
REDDIT = "https://www.reddit.com"
# Bodies Reddit shows in place of deleted or removed text: there is no text to replay.
GONE = frozenset({"[deleted]", "[removed]"})
# Why an item gives no Record (extras): deleted or removed when the archive captured it, or
# hidden then and restored by the archive's second fetch at a time nothing records.
GONE_REASONS = ("deleted_or_removed", "restored_later")
# Every key an item's payload may hold. Score, votes, comment counts, awards, flair, NSFW and
# moderation flags, the author and the archive's own fields (retrieved_on, _meta) never enter a
# Record; retrieved_on is read only to check an edit time.
PAYLOAD_KEYS = frozenset({
    "id", "fullname", "kind", "subreddit", "title", "text", "url", "domain", "is_self",
    "thread_id", "parent_id", "permalink_url", "created_utc", "edited_at",
})

ID = re.compile(r"[0-9a-z]{1,16}")
_FULLNAME = re.compile(r"t[13]_[0-9a-z]{1,16}")


class InvalidItem(ValueError):
    """An item of a page that cannot become a Record; the message is the reason's detail."""


class EditedWithoutTime(ValueError):
    """``edited: true``: the archived text is an edited version, but the edit time is unknown."""


class EditTimeInconsistent(ValueError):
    """An edit time before the item's creation or after the archive retrieved it: the archived
    text cannot be that version, so neither time can be trusted."""


class Gone(ValueError):
    """No text to replay: the message is one of ``GONE_REASONS``."""


@dataclass(frozen=True)
class ArchivedItem:
    """One version of one submission or comment with text to replay, as a page holds it.

    ``vintage`` is ``created`` for the text as posted, or ``edited-<epoch>`` for the version
    after an edit (the edit's second, rounded up); ``version`` is that second, so a later edited
    version supersedes an earlier one. ``reference`` says where the time evidence is: the page's
    URL with a fragment naming the item and its times. ``capture`` is the page it was read from.
    """

    kind: str
    fullname: str
    vintage: str
    version: int
    available_at: datetime
    reference: str
    payload: dict[str, Any]
    capture: CapturedArtifact

    @property
    def created_at(self) -> datetime:
        return datetime.fromisoformat(self.payload["created_utc"])


def parse_item(item: Any, kind: str, subreddit: str, capture: CapturedArtifact) -> ArchivedItem:
    """One item of a ``kind`` page of ``subreddit``; raises Gone, EditedWithoutTime,
    EditTimeInconsistent or InvalidItem."""
    if not isinstance(item, dict):
        raise InvalidItem("not_an_object")
    native = item.get("id")
    if not isinstance(native, str) or not ID.fullmatch(native):
        raise InvalidItem("id")
    created = epoch(item.get("created_utc"))
    if created is None:
        raise InvalidItem("created_utc")
    name = item.get("subreddit")
    if not isinstance(name, str) or name.lower() != subreddit.lower():
        raise InvalidItem("subreddit")
    text = item.get("selftext" if kind == "submission" else "body")
    if not isinstance(text, str) or (kind == "comment" and not text.strip()):
        raise InvalidItem("text")
    meta = item.get("_meta")
    if isinstance(meta, dict) and meta.get("was_initially_deleted") is True:
        # Hidden when the archive first fetched it; the text is the second fetch's, about 36 h
        # later, and when it became public in between is not recorded (Arctic Shift's
        # file_content_explanations.md, 2023-11+).
        raise Gone("restored_later")
    if text.strip() in GONE or (kind == "submission" and item.get("removed_by_category") is not None):
        # Deleted or removed when the archive captured it. A link post has no body to show it,
        # but its removed_by_category keeps the first fetch's value (the second fetch does not
        # update it), so a post removed seconds after posting is never replayed as public.
        raise Gone("deleted_or_removed")
    edited = item.get("edited")
    if edited is True:
        raise EditedWithoutTime()
    if edited is not False and seconds(edited) is None:
        raise InvalidItem("edited")
    fullname = f"{PREFIXES[kind]}_{native}"
    created_at = datetime.fromtimestamp(created, UTC)
    # One fragment: the page's own (the filter it names) and then where the evidence is in it.
    page, _, derivation = capture.url.partition("#")
    reference = f"{page}#{derivation + ';' if derivation else ''}id={fullname};created_utc={created}"
    if edited is False:
        # The archived text is the text as posted: public from its creation.
        available_at, version, vintage, edited_at = created_at, created, "created", None
    else:
        # The archived text is the version after the last edit, public from the edit; the text
        # as first posted is not in the archive. The archive can only hold a version that existed
        # when it retrieved the item, so the edit lies between creation and retrieval.
        retrieved = seconds(item.get("retrieved_on"))
        if retrieved is None:
            raise InvalidItem("retrieved_on")
        if edited < created:
            raise EditTimeInconsistent("before_created")
        if edited > retrieved:
            raise EditTimeInconsistent("after_retrieved")
        available_at = datetime.fromtimestamp(edited, UTC)
        version = math.ceil(edited)
        vintage, edited_at = f"edited-{version}", available_at.isoformat()
        reference += f";edited={seconds(edited)}"
    payload: dict[str, Any] = {"id": native, "fullname": fullname, "kind": kind, "subreddit": name}
    if kind == "submission":
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise InvalidItem("title")
        url, domain = item.get("url"), item.get("domain")
        payload.update(title=unescape(title), text=unescape(text),
                       url=unescape(url) if isinstance(url, str) and url else None,
                       domain=domain if isinstance(domain, str) and domain else None,
                       is_self=item.get("is_self") is True, thread_id=native)
    else:
        link, parent = item.get("link_id"), item.get("parent_id")
        if not (isinstance(link, str) and link.startswith("t3_") and _FULLNAME.fullmatch(link)):
            raise InvalidItem("link_id")
        if not (isinstance(parent, str) and _FULLNAME.fullmatch(parent)):
            raise InvalidItem("parent_id")
        payload.update(text=unescape(text), thread_id=link[3:], parent_id=parent)
    permalink = item.get("permalink")
    if not (isinstance(permalink, str) and permalink.startswith(f"/r/{name}/")):
        permalink = (f"/r/{name}/comments/{native}/" if kind == "submission"
                     else f"/r/{name}/comments/{payload['thread_id']}/_/{native}/")
    payload.update(permalink_url=REDDIT + permalink, created_utc=created_at.isoformat(),
                   edited_at=edited_at)
    return ArchivedItem(kind, fullname, vintage, version, available_at, reference, payload, capture)


def epoch(value: Any) -> int | None:
    """Whole epoch seconds (``created_utc`` is an integer, sometimes written as 1.7e9 float)."""
    found = seconds(value)
    return int(found) if found is not None and float(found).is_integer() else None


def seconds(value: Any) -> int | float | None:
    """A finite, positive epoch time in seconds; None for anything else (booleans included)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return int(value) if float(value).is_integer() else value
