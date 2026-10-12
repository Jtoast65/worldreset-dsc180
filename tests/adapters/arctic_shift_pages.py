"""Synthetic Arctic Shift API items and pages for the Reddit Source tests.

Items carry every field the archive carries that must never reach a Record (score, flair, the
author, the archive's own fields); pages are saved as ``acquire.py`` saves them: the items
without author keys, under the request URL plus ``#without=author*``. Shared by
``test_reddit_archive.py`` (the code both Sources share, ``worldreset.adapters._reddit``),
``test_reddit_submissions.py`` and ``test_reddit_comment_bundles.py``.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from worldreset.adapters._reddit import acquire as acquire_module
from worldreset.adapters._reddit.pages import API, ENDPOINTS, FILTERED, page_name, without_authors
from worldreset.adapters.capture import record_capture

DAY = date(2026, 8, 15)
START = 1786752000                       # 2026-08-15T00:00:00Z
NEXT = START + 86400
CAPTURED = datetime(2026, 10, 10, tzinfo=UTC)
GONE = {"[deleted]", "[removed]"}


def at(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, UTC)


def mutable(created: int, retrieved: int | None = None) -> dict[str, Any]:
    """Fields that change after posting or describe the author or the archive, never the text.
    The archive retrieves an item 15 s after posting unless ``retrieved`` says when."""
    return {"author": "someone", "author_fullname": "t2_abc", "author_flair_text": "Verified",
            "score": 120, "ups": 120, "downs": 0, "total_awards_received": 1, "all_awardings": [],
            "gilded": 0, "locked": False, "stickied": False, "distinguished": None,
            "removal_reason": None, "mod_note": None, "banned_by": None,
            "retrieved_on": created + 15 if retrieved is None else retrieved,
            "_meta": {"retrieved_2nd_on": created + 129600}}


def submission(sid: str, created: int, *, title: str = "Ceasefire talks resume in Doha",
               selftext: str = "", link: str | None = "https://apnews.com/article/doha",
               edited: object = False, subreddit: str = "worldnews",
               retrieved: int | None = None) -> dict[str, Any]:
    return {"id": sid, "name": f"t3_{sid}", "subreddit": subreddit, "title": title,
            "selftext": selftext, "created_utc": created, "created": created, "edited": edited,
            "is_self": link is None,
            "url": link or f"https://www.reddit.com/r/{subreddit}/comments/{sid}/x/",
            "domain": "apnews.com" if link else f"self.{subreddit}",
            "permalink": f"/r/{subreddit}/comments/{sid}/x/",
            "num_comments": 42, "upvote_ratio": 0.97, "link_flair_text": "Middle East",
            "over_18": False, "removed_by_category": None, **mutable(created, retrieved)}


def comment(cid: str, created: int, body: str, *, thread: str = "1voa000",
            parent: str | None = None, edited: object = False,
            subreddit: str = "worldnews", retrieved: int | None = None) -> dict[str, Any]:
    return {"id": cid, "name": f"t1_{cid}", "subreddit": subreddit, "body": body,
            "link_id": f"t3_{thread}", "parent_id": parent or f"t3_{thread}",
            "created_utc": created, "created": created, "edited": edited,
            "permalink": f"/r/{subreddit}/comments/{thread}/x/{cid}/",
            "controversiality": 0, "score_hidden": False, "collapsed": False,
            **mutable(created, retrieved)}


def page_url(kind: str, subreddit: str, after: int, *, before: int = NEXT, limit: int = 100) -> str:
    return f"{API}/{ENDPOINTS[kind]}/search?" + urlencode(
        {"subreddit": subreddit, "after": after, "before": before, "limit": limit, "sort": "asc"})


def write_page(root: Path, kind: str, items: list[dict[str, Any]], *, subreddit: str = "worldnews",
               day: date = DAY, number: int = 1, after: int | None = None, limit: int = 100,
               body: bytes | None = None, filtered: bool = True) -> None:
    """A page as acquire.py saves it: the items without author keys, under the request URL plus
    FILTERED. ``filtered=False`` keeps the author keys and the bare URL, as the API serves it."""
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    url = page_url(kind, subreddit, start - 1 if after is None else after,
                   before=start + 86400, limit=limit)
    if body is None:
        body = json.dumps({"data": [without_authors(item) for item in items] if filtered else items}).encode()
    record_capture(root, page_name(kind, subreddit, day, number), url, body, captured_at=CAPTURED,
                   final_url=url + FILTERED if filtered else None)


def selection(*, subreddits: tuple[str, ...] = ("worldnews",), start: date = DAY,
              end: date = DAY) -> dict[str, Any]:
    return {"subreddits": list(subreddits), "start_day": start.isoformat(), "end_day": end.isoformat()}


def fake_archive(monkeypatch, answer) -> list[httpx.Request]:
    """Serve acquire.py's requests with ``answer(request) -> httpx.Response`` through a mock
    transport, so the requests are the ones httpx would send; returns the requests seen."""
    seen: list[httpx.Request] = []
    client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer(request)

    monkeypatch.setattr(acquire_module.httpx, "Client",
                        lambda **options: client(transport=httpx.MockTransport(handler), **options))
    monkeypatch.setattr(acquire_module, "PAUSE_SECONDS", 0)
    return seen
