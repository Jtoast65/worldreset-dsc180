"""Reddit through the Arctic Shift archive: Records, Available-at, Gaps and leakage checks from
small synthetic API pages.

The leakage checks are numbered as in the Source study (T1, T2, T3, T5): the gate is the
creation or edit time and never later state; the payload is an allowlist; fields that change
after posting (score, flair, the counts and flags of the archive's second fetch) cannot change a
Record, and text only that fetch holds is never replayed; a comment is never older than its
thread. The time rule holds for any year: an item the archive captured
months late keeps its exact time, and an edit time must lie between creation and retrieval.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import pytest

from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.reddit import acquire as acquire_module
from worldreset.adapters.reddit.adapter import (
    API,
    ENDPOINTS,
    FILTERED,
    PAYLOAD_KEYS,
    RedditAdapter,
    _record,
    page_name,
    without_authors,
)
from worldreset.core.models import Record
from worldreset.core.time_rules import end_of_day

DAY = date(2026, 8, 15)
START = 1786752000                       # 2026-08-15T00:00:00Z
NEXT = START + 86400
CAPTURED = datetime(2026, 10, 10, tzinfo=UTC)
GONE = {"[deleted]", "[removed]"}


def _at(epoch: int) -> datetime:
    return datetime.fromtimestamp(epoch, UTC)


# --- synthetic API items: every field the archive carries that must never reach a Record ------

def _mutable(created: int, retrieved: int | None = None) -> dict[str, Any]:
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
            "over_18": False, "removed_by_category": None, **_mutable(created, retrieved)}


def comment(cid: str, created: int, body: str, *, thread: str = "1voa000",
            parent: str | None = None, edited: object = False,
            subreddit: str = "worldnews", retrieved: int | None = None) -> dict[str, Any]:
    return {"id": cid, "name": f"t1_{cid}", "subreddit": subreddit, "body": body,
            "link_id": f"t3_{thread}", "parent_id": parent or f"t3_{thread}",
            "created_utc": created, "created": created, "edited": edited,
            "permalink": f"/r/{subreddit}/comments/{thread}/x/{cid}/",
            "controversiality": 0, "score_hidden": False, "collapsed": False,
            **_mutable(created, retrieved)}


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
              end: date = DAY, kinds: tuple[str, ...] = ("submission", "comment")) -> dict[str, Any]:
    return {"subreddits": list(subreddits), "start_day": start.isoformat(),
            "end_day": end.isoformat(), "kinds": list(kinds)}


def sample_items() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """A link post, a self post and an edited self post; a comment on each, an edited reply the
    archive captured 108 days late, a reply edited with no time, and one deleted and one removed
    comment."""
    posts = [submission("1voa000", START, title="Ceasefire talks resume in Doha &amp; Cairo"),
             submission("1vob000", START + 600, title="Daily discussion",
                        selftext="Rules &gt; read them &amp; post here.", link=None),
             submission("1voc000", START + 7200, title="Grain corridor reopens",
                        selftext="Edited with a source.", link=None, edited=START + 7500.0,
                        retrieved=START + 7600)]
    comments = [comment("p3a0001", START + 60, "Talks resumed &quot;without preconditions&quot;."),
                comment("p3a0002", START + 700, "Sticky notes", thread="1vob000"),
                comment("p3a0003", START + 900, "Source: the ministry.",
                        parent="t1_p3a0001", edited=START + 4000.0, retrieved=START + 108 * 86400),
                comment("p3a0004", START + 1000, "[deleted]"),
                comment("p3a0005", START + 1100, "[removed]", thread="1vob000"),
                comment("p3a0006", START + 1200, "Edited, time unknown", edited=True)]
    return posts, comments


def write_sample(raw_root: Path) -> dict[str, Any]:
    """One subreddit-day: a page of submissions and a page of comments (the registry's manifest
    contract runs the Adapter over it)."""
    posts, comments = sample_items()
    write_page(raw_root, "submission", posts)
    write_page(raw_root, "comment", comments)
    return selection()


def run(root: Path, chosen: dict[str, Any] | None = None):
    return RedditAdapter(root, chosen or selection()).run(run_id="test")


def by_id(records) -> dict[str, Record]:
    return {record.payload["fullname"]: record for record in records}


# --- Available-at ------------------------------------------------------------------------------

def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    result = run(tmp_path, write_sample(tmp_path))
    records = by_id(result.records)
    assert sorted(records) == ["t1_p3a0001", "t1_p3a0002", "t1_p3a0003",
                               "t3_1voa000", "t3_1vob000", "t3_1voc000"]
    post = records["t3_1voa000"]
    assert post.record_id == "reddit:t3_1voa000:created"
    assert (post.logical_key, post.vintage_key, post.native_order) == ("t3_1voa000", "created", START)
    assert post.available_at == _at(START)
    assert (post.availability.precision, post.availability.basis) == ("exact", "source_declared_time")
    assert post.availability.reference == (page_url("submission", "worldnews", START - 1)
                                           + "#without=author*;id=t3_1voa000;created_utc=1786752000")
    assert post.payload_kind == "submission" and post.license_tag == (
        "reddit-user-content:arctic-shift-archive:no-license-stated")
    assert records["t1_p3a0001"].available_at == _at(START + 60)
    # The archived text of an edited item is its edited version: visible from the edit time.
    assert records["t3_1voc000"].available_at == _at(START + 7500)
    assert records["t1_p3a0003"].available_at == _at(START + 4000)
    assert result.manifest.complete_coverage_frontier is None     # the "edited: true" Gap blocks
    assert result.manifest.discovery_cursor == "2026-08-15"
    assert result.manifest.counts.expected_records is None


def test_an_edited_item_is_a_version_gated_at_its_edit_time(tmp_path: Path) -> None:
    result = run(tmp_path, write_sample(tmp_path))
    edited = by_id(result.records)["t3_1voc000"]
    assert edited.record_id == f"reddit:t3_1voc000:edited-{START + 7500}"
    assert (edited.vintage_key, edited.native_order) == (f"edited-{START + 7500}", START + 7500)
    assert edited.payload["edited_at"] == _at(START + 7500).isoformat()
    assert edited.payload["created_utc"] == _at(START + 7200).isoformat()
    assert f"edited={START + 7500}" in edited.availability.reference
    assert result.manifest.extras["edited_when_archived"] == {"submission": 1, "comment": 1}
    # "edited": true says the text changed but not when: no Record, a Gap that blocks the day.
    [gap] = [gap for gap in result.gaps if gap.reason.startswith("edited_without_time")]
    assert gap.locator == "t1_p3a0006"
    assert result.manifest.counts.raw_only_rows == 1


@pytest.mark.parametrize(("edited", "retrieved", "reason"), [
    (START + 100.0, START + 600, "edit_time_inconsistent:before_created"),
    (START + 700.0, START + 600, "edit_time_inconsistent:after_retrieved"),
    (START + 550.0, None, "invalid_item:retrieved_on"),
], ids=["before_created", "after_retrieved", "no_retrieved_on"])
def test_an_edit_time_outside_creation_and_retrieval_is_a_gap(
    tmp_path: Path, edited: float, retrieved: int | None, reason: str,
) -> None:
    """The archived text is the version the archive retrieved, so its edit lies between the
    item's creation and that retrieval; any other edit time cannot be trusted, nor can a
    creation time it contradicts."""
    item = submission("1voa000", START + 500, edited=edited, retrieved=retrieved)
    if retrieved is None:
        del item["retrieved_on"]
    write_page(tmp_path, "submission", [item, submission("1vob000", START + 800)])
    result = run(tmp_path, selection(kinds=("submission",)))
    assert [record.payload["id"] for record in result.records] == ["1vob000"]
    assert [(gap.locator, gap.reason) for gap in result.gaps] == [("t3_1voa000", reason)]
    assert result.manifest.counts.raw_only_rows == 1
    assert result.manifest.complete_coverage_frontier is None      # the day is not complete


@pytest.mark.parametrize("edited", [START + 500, START + 600], ids=["at_creation", "at_retrieval"])
def test_an_edit_at_either_end_of_the_span_is_kept(tmp_path: Path, edited: int) -> None:
    write_page(tmp_path, "submission", [submission("1voa000", START + 500, edited=edited,
                                                   retrieved=START + 600)])
    [record] = run(tmp_path, selection(kinds=("submission",))).records
    assert record.available_at == _at(edited)


def test_an_item_without_an_edited_field_is_a_gap(tmp_path: Path) -> None:
    item = submission("1voa000", START + 500)
    del item["edited"]
    write_page(tmp_path, "submission", [item])
    result = run(tmp_path, selection(kinds=("submission",)))
    assert not result.records and [gap.reason for gap in result.gaps] == ["invalid_item:edited"]


def test_an_item_removed_or_hidden_at_capture_gives_no_record(tmp_path: Path) -> None:
    """What the archive's first fetch saw removed gives no Record: a link post has no body to say
    so, but its removed_by_category is the first fetch's. Text the second fetch restored, about
    36 h later, was public from a time nothing records. Text deleted only after the capture is
    kept, at its creation time."""
    removed_link = {**submission("1voa000", START + 10), "removed_by_category": "moderator"}
    restored_post = {**submission("1vob000", START + 20, selftext="Back after review.", link=None),
                     "removed_by_category": "reddit",
                     "_meta": {"was_initially_deleted": True, "removal_type": "reddit",
                               "is_edited": True, "retrieved_2nd_on": START + 129620}}
    restored_reply = {**comment("p3a0001", START + 30, "Approved later."),
                      "_meta": {"was_initially_deleted": True, "removal_type": "removed",
                                "is_edited": True, "retrieved_2nd_on": START + 129630}}
    deleted_later = {**comment("p3a0002", START + 40, "Deleted a week later."),
                     "_meta": {"was_deleted_later": True, "removal_type": "deleted",
                               "retrieved_2nd_on": START + 129640}}
    write_page(tmp_path, "submission", [removed_link, restored_post, submission("1voc000", START + 50)])
    write_page(tmp_path, "comment", [restored_reply, deleted_later])
    result = run(tmp_path)
    assert {record.logical_key: record.available_at for record in result.records} == {
        "t3_1voc000": _at(START + 50), "t1_p3a0002": _at(START + 40)}
    assert result.manifest.extras["deleted_or_removed"] == {"submission": 1, "comment": 0}
    assert result.manifest.extras["restored_later"] == {"submission": 1, "comment": 1}
    assert not result.gaps and result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")


def test_a_late_captured_day_keeps_exact_times_and_lacks_only_deleted_items(tmp_path: Path) -> None:
    """2019-06-15, archived 108 days later (as Arctic Shift holds r/CredibleDefense that day):
    text as posted opens at creation, a text edited before the capture at its edit time, a text
    marked edited with no time is a Gap, and a deleted text gives no Record."""
    day = date(2019, 6, 15)
    start = 1560556800                                  # 2019-06-15T00:00:00Z
    late = start + 108 * 86400
    write_page(tmp_path, "submission", [], subreddit="CredibleDefense", day=day)
    write_page(tmp_path, "comment", [
        comment("er6udld", start + 917, "As posted.", thread="bzxam2", subreddit="CredibleDefense",
                retrieved=late),
        comment("era4pmo", start + 79078, "Edited four minutes later.", thread="bzxam2",
                subreddit="CredibleDefense", edited=start + 79339, retrieved=late),
        comment("era5000", start + 80000, "Edited, time unknown.", thread="bzxam2",
                subreddit="CredibleDefense", edited=True, retrieved=late),
        comment("era6000", start + 81000, "[deleted]", thread="bzxam2", subreddit="CredibleDefense",
                retrieved=late),
    ], subreddit="CredibleDefense", day=day)
    result = run(tmp_path, selection(subreddits=("CredibleDefense",), start=day, end=day))
    assert {record.record_id: record.available_at for record in result.records} == {
        "reddit:t1_er6udld:created": _at(start + 917),
        f"reddit:t1_era4pmo:edited-{start + 79339}": _at(start + 79339)}
    assert [(gap.locator, gap.reason) for gap in result.gaps] == [("t1_era5000", "edited_without_time")]
    assert result.manifest.extras["deleted_or_removed"] == {"submission": 0, "comment": 1}
    assert result.manifest.extras["edited_when_archived"] == {"submission": 0, "comment": 1}
    assert result.manifest.discovery_cursor == "2019-06-15"


def test_t1_available_at_is_the_edit_time_or_created_utc_and_never_before_creation(tmp_path: Path) -> None:
    posts, comments = sample_items()
    raw = {f"t3_{item['id']}": item for item in posts} | {f"t1_{item['id']}": item for item in comments}
    records = run(tmp_path, write_sample(tmp_path)).records
    for record in records:
        item = raw[record.logical_key]
        opens = item["created_utc"] if item["edited"] is False else item["edited"]
        assert record.available_at == datetime.fromtimestamp(opens, UTC), record.record_id
        assert item["created_utc"] <= opens <= item["retrieved_on"]
    assert len(records) == 6


def test_a_fractional_edit_time_keeps_its_microseconds_and_rounds_the_version_up(tmp_path: Path) -> None:
    write_page(tmp_path, "submission", [submission("1voa000", START + 500, edited=START + 750.25,
                                                   retrieved=START + 900)])
    [record] = run(tmp_path, selection(kinds=("submission",))).records
    assert record.available_at == _at(START + 750) + timedelta(microseconds=250000)
    assert (record.vintage_key, record.native_order) == (f"edited-{START + 751}", START + 751)
    assert f"edited={START + 750.25}" in record.availability.reference


def test_day_boundaries_are_utc_and_items_outside_the_day_are_not_emitted(tmp_path: Path) -> None:
    write_page(tmp_path, "submission", [submission("1voa000", START),
                                        submission("1voz000", NEXT - 1),
                                        submission("1vp0000", NEXT)])     # the next UTC day
    write_page(tmp_path, "comment", [])
    result = run(tmp_path)
    assert {record.payload["id"]: record.available_at for record in result.records} == {
        "1voa000": _at(START), "1voz000": datetime(2026, 8, 15, 23, 59, 59, tzinfo=UTC)}
    assert result.manifest.extras["outside_window"] == 1 and not result.gaps
    assert result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")


def test_a_missing_day_is_a_gap_and_the_frontier_ends_the_day_before(tmp_path: Path) -> None:
    write_page(tmp_path, "submission", [submission("1voa000", START + 5)])
    result = run(tmp_path, selection(end=DAY + timedelta(days=1), kinds=("submission",)))
    [gap] = result.gaps
    assert gap.reason == "capture_unavailable:FileNotFoundError"
    assert gap.locator == page_name("submission", "worldnews", DAY + timedelta(days=1), 1)
    assert result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")
    assert result.manifest.discovery_cursor == "2026-08-16"


# --- pages ---------------------------------------------------------------------------------------

def test_a_full_last_page_means_the_chain_was_cut_short(tmp_path: Path) -> None:
    write_page(tmp_path, "comment", [comment(f"p3b{n:04d}", START + n, "text") for n in range(3)],
               limit=3)
    result = run(tmp_path, selection(kinds=("comment",)))
    assert len(result.records) == 3
    assert [gap.reason for gap in result.gaps] == ["page_chain_truncated"]
    assert result.manifest.complete_coverage_frontier is None


def test_overlapping_pages_collapse_and_a_short_page_ends_the_chain(tmp_path: Path) -> None:
    """The archive's `after` is exclusive, so the next page restarts one second before the last
    item of the previous one and items sharing that second come twice."""
    first = [comment("p3b0001", START + 10, "a"), comment("p3b0002", START + 20, "b")]
    second = [comment("p3b0002", START + 20, "b"), comment("p3b0003", START + 20, "c")]
    write_page(tmp_path, "comment", first, limit=2)
    write_page(tmp_path, "comment", second + [comment("p3b0004", START + 30, "d")],
               number=2, after=START + 19, limit=4)
    result = run(tmp_path, selection(kinds=("comment",)))
    assert sorted(record.payload["id"] for record in result.records) == [
        "p3b0001", "p3b0002", "p3b0003", "p3b0004"]
    assert result.manifest.counts.duplicate_copies == 1
    assert result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")


def test_a_page_that_skips_past_the_previous_page_is_a_gap(tmp_path: Path) -> None:
    """Starting the next page at the last item's own second would drop the items sharing it."""
    write_page(tmp_path, "comment", [comment("p3b0001", START + 10, "a"),
                                     comment("p3b0002", START + 20, "b")], limit=2)
    write_page(tmp_path, "comment", [comment("p3b0003", START + 30, "c")], number=2,
               after=START + 20, limit=2)
    result = run(tmp_path, selection(kinds=("comment",)))
    assert [gap.reason for gap in result.gaps] == ["invalid_page:after_skips_items"]
    assert len(result.records) == 2


@pytest.mark.parametrize(("body", "reason"), [
    (b"<html>maintenance</html>", "invalid_page:not_json"),
    (b'{"error": "Timeout. Maybe slow down a bit"}', "invalid_page:no_data_list"),
])
def test_an_error_page_is_a_gap(tmp_path: Path, body: bytes, reason: str) -> None:
    write_page(tmp_path, "submission", [], body=body)
    result = run(tmp_path, selection(kinds=("submission",)))
    assert [gap.reason for gap in result.gaps] == [reason] and not result.records


def test_a_page_for_another_subreddit_or_day_is_a_gap(tmp_path: Path) -> None:
    record_capture(tmp_path, page_name("submission", "worldnews", DAY, 1),
                   page_url("submission", "news", START - 1), b'{"data": []}', captured_at=CAPTURED)
    result = run(tmp_path, selection(kinds=("submission",)))
    assert [gap.reason for gap in result.gaps] == ["invalid_page:url_not_this_stream"]


def test_any_day_is_accepted_and_a_malformed_selection_is_refused(tmp_path: Path) -> None:
    assert RedditAdapter(tmp_path, selection(start=date(2010, 3, 1), end=date(2010, 3, 2))).days == [
        date(2010, 3, 1), date(2010, 3, 2)]
    with pytest.raises(ValueError, match="kinds"):
        RedditAdapter(tmp_path, selection(kinds=("post",)))
    with pytest.raises(ValueError, match="subreddit"):
        RedditAdapter(tmp_path, selection(subreddits=("../news",)))
    with pytest.raises(ValueError, match="only inside them"):
        RedditAdapter(tmp_path, {"parts": [selection()], **selection()})
    with pytest.raises(ValueError, match="'parts' must list"):
        RedditAdapter(tmp_path, {"parts": []})
    with pytest.raises(ValueError, match="r/WorldNews comments on 2026-08-15 twice"):
        RedditAdapter(tmp_path, {"parts": [selection(), selection(subreddits=("WorldNews",),
                                                                  kinds=("comment",))]})


def test_parts_read_their_own_streams_and_a_window_needs_contiguous_days(tmp_path: Path) -> None:
    """One run reads comments of one subreddit and only the submissions of another; the run
    states a frontier only when its days form one window."""
    write_page(tmp_path, "submission", [submission("1voa000", START + 5, subreddit="CredibleDefense")],
               subreddit="CredibleDefense")
    write_page(tmp_path, "comment", [comment("p3a0001", START + 60, "ok", subreddit="CredibleDefense")],
               subreddit="CredibleDefense")
    write_page(tmp_path, "submission", [submission("1vob000", START + 7)])
    parts = {"parts": [selection(subreddits=("CredibleDefense",)),
                       selection(kinds=("submission",))]}
    result = run(tmp_path, parts)
    assert sorted(record.record_id for record in result.records) == [
        "reddit:t1_p3a0001:created", "reddit:t3_1voa000:created", "reddit:t3_1vob000:created"]
    assert not result.gaps and result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")
    # One stream covers a day the others do not: the end of that day would claim r/worldnews
    # complete, which was not read, so there is no frontier.
    write_page(tmp_path, "submission", [], subreddit="CredibleDefense", day=DAY + timedelta(days=1))
    write_page(tmp_path, "comment", [], subreddit="CredibleDefense", day=DAY + timedelta(days=1))
    uneven = {"parts": [selection(subreddits=("CredibleDefense",), end=DAY + timedelta(days=1)),
                        selection(kinds=("submission",))]}
    result = run(tmp_path, uneven)
    assert len(result.records) == 3 and not result.gaps
    assert result.manifest.complete_coverage_frontier is None
    # A part on another day, with days between them unread: no window, no frontier.
    later = DAY + timedelta(days=3)
    write_page(tmp_path, "submission", [submission("1vp0000", START + 3 * 86400 + 9)],
               day=later)
    result = run(tmp_path, {"parts": [*parts["parts"],
                                      selection(start=later, end=later, kinds=("submission",))]})
    assert len(result.records) == 4 and not result.gaps
    assert result.manifest.complete_coverage_frontier is None
    assert result.manifest.discovery_cursor == later.isoformat()


# --- leakage checks --------------------------------------------------------------------------------

def _keys(value: Any) -> set[str]:
    """Every key of a payload, nested ones included."""
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _keys(item)}
    return set()


def test_t2_payloads_hold_only_allowlisted_keys_and_no_deleted_body(tmp_path: Path) -> None:
    result = run(tmp_path, write_sample(tmp_path))
    for record in result.records:
        assert _keys(record.payload) <= PAYLOAD_KEYS, record.record_id
        assert record.payload["text"].strip() not in GONE
        assert record.payload["kind"] == record.payload_kind
    forbidden = {"score", "ups", "downs", "upvote_ratio", "num_comments", "author",
                 "author_fullname", "link_flair_text", "author_flair_text", "over_18", "locked",
                 "stickied", "distinguished", "retrieved_on", "_meta", "removal_reason"}
    assert not forbidden & PAYLOAD_KEYS
    assert "someone" not in json.dumps([record.payload for record in result.records])
    # Deleted and removed bodies are counted, not Gaps: nothing the archive holds is missing.
    assert result.manifest.extras["deleted_or_removed"] == {"submission": 0, "comment": 2}
    assert not [gap for gap in result.gaps if "deleted" in gap.reason or "removed" in gap.reason]


def test_html_entities_are_unescaped(tmp_path: Path) -> None:
    records = by_id(run(tmp_path, write_sample(tmp_path)).records)
    assert records["t3_1voa000"].payload["title"] == "Ceasefire talks resume in Doha & Cairo"
    assert records["t3_1vob000"].payload["text"] == "Rules > read them & post here."
    assert records["t1_p3a0001"].payload["text"] == 'Talks resumed "without preconditions".'


def _content(record: Record) -> Record:
    """A Record without its provenance, which names the page's bytes and so changes with them."""
    return replace(record, provenance={})


@pytest.mark.parametrize("change", [
    {"score": 99999, "ups": 99999, "num_comments": 5000, "upvote_ratio": 0.5},
    {"link_flair_text": "Removed: misleading", "author_flair_text": "Banned"},
    {"_meta": {"retrieved_2nd_on": 1, "was_deleted_later": True, "is_edited": True}},
    {"retrieved_on": 1900000000},
    {"author": "[deleted]", "distinguished": "moderator", "stickied": True, "locked": True},
], ids=["score", "flair", "meta", "retrieved_on", "author_and_moderation"])
def test_t3_fields_that_change_after_posting_cannot_change_a_record(tmp_path: Path, change: dict) -> None:
    before = run(tmp_path / "before", write_sample(tmp_path / "before")).records
    posts, comments = sample_items()
    write_page(tmp_path / "after", "submission", [{**item, **change} for item in posts])
    write_page(tmp_path / "after", "comment", [{**item, **change} for item in comments])
    after = run(tmp_path / "after").records
    assert [record.record_id for record in after] == [record.record_id for record in before]
    assert [_content(record) for record in after] == [_content(record) for record in before]


def test_t5_a_comment_is_never_older_than_its_thread_or_parent(tmp_path: Path) -> None:
    records = run(tmp_path / "sample", write_sample(tmp_path / "sample")).records
    created = {record.payload["fullname"]: record.payload["created_utc"] for record in records}
    checked = 0
    for record in records:
        if record.payload_kind == "comment":
            for elder in (f"t3_{record.payload['thread_id']}", record.payload["parent_id"]):
                if elder in created:
                    assert created[elder] <= record.payload["created_utc"]
                    checked += 1
    assert checked >= 3
    # A comment the archive dates before its own submission is dropped, never emitted.
    write_page(tmp_path / "bad", "submission", [submission("1voa000", START + 500)])
    write_page(tmp_path / "bad", "comment", [comment("p3a0001", START + 400, "too early")])
    result = run(tmp_path / "bad")
    assert [record.payload["id"] for record in result.records] == ["1voa000"]
    assert [gap.reason for gap in result.gaps] == ["created_before_its_thread_or_parent"]
    # A reply the archive dates before the comment it replies to is dropped too.
    write_page(tmp_path / "bad-reply", "submission", [submission("1voa000", START)])
    write_page(tmp_path / "bad-reply", "comment", [
        comment("p3a0001", START + 400, "parent"),
        comment("p3a0002", START + 300, "reply", parent="t1_p3a0001")])
    result = run(tmp_path / "bad-reply")
    assert sorted(record.payload["id"] for record in result.records) == ["1voa000", "p3a0001"]
    assert [(gap.locator, gap.reason) for gap in result.gaps] == [
        ("t1_p3a0002", "created_before_its_thread_or_parent")]


def test_thread_and_parent_links_and_urls(tmp_path: Path) -> None:
    records = by_id(run(tmp_path, write_sample(tmp_path)).records)
    post, self_post = records["t3_1voa000"], records["t3_1vob000"]
    reply = records["t1_p3a0003"]
    assert (post.payload["thread_id"], post.payload["url"], post.payload["domain"],
            post.payload["is_self"]) == ("1voa000", "https://apnews.com/article/doha", "apnews.com", False)
    assert post.payload["text"] == "" and self_post.payload["is_self"] is True
    assert (reply.payload["thread_id"], reply.payload["parent_id"]) == ("1voa000", "t1_p3a0001")
    assert reply.payload["permalink_url"] == "https://www.reddit.com/r/worldnews/comments/1voa000/x/p3a0003/"
    assert "title" not in reply.payload and "url" not in reply.payload


# --- acquisition ---------------------------------------------------------------------------------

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


def test_acquire_pages_through_a_day_without_any_personal_identifier(tmp_path: Path, monkeypatch) -> None:
    """acquire() against a fake archive: pages restart one second before the last item, end at
    a short page, send a generic User-Agent, and the Adapter finds the chain complete."""
    items = {"submission": [submission(f"1vo{n:04d}", START + n // 2) for n in range(7)],
             "comment": [comment(f"p3c{n:04d}", START + 100 + n, "text") for n in range(4)]}

    def answer(request: httpx.Request) -> httpx.Response:
        query = dict(request.url.params)
        kind = "submission" if "/posts/" in request.url.path else "comment"
        chosen = [item for item in items[kind]
                  if int(query["after"]) < item["created_utc"] < int(query["before"])]
        return httpx.Response(200, json={"data": chosen[:int(query["limit"])]})

    requests = fake_archive(monkeypatch, answer)
    chosen = acquire_module.acquire_selection(tmp_path, selection(), page_limit=3, max_pages=10)
    assert chosen == selection()
    assert json.loads((tmp_path / "selection.json").read_text()) == chosen
    assert all(request.headers["User-Agent"] == "WorldReset-research" for request in requests)
    assert not any("@" in value for request in requests for value in request.headers.values())
    afters = [int(request.url.params["after"]) for request in requests if "/posts/" in request.url.path]
    assert afters[0] == START - 1 and afters[1] == START and len(afters) == 4
    result = run(tmp_path, chosen)
    assert len(result.records) == 11 and not result.gaps
    assert result.manifest.counts.duplicate_copies > 0
    assert result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")


def test_acquire_retries_a_timeout_or_rate_limit_after_a_growing_wait(tmp_path: Path, monkeypatch) -> None:
    """The archive answers 422 when a query times out and 429 when it rate-limits; both are
    retried, as are a 5xx and a dropped connection, after 2 s, 4 s, 8 s, ... or the
    X-RateLimit-Reset it sends when that is longer. Other errors are not retried."""
    answers = [(422, {}), (429, {"X-RateLimit-Reset": "9"}), (503, {}), (0, {}), (200, {})]
    waits: list[float] = []

    def answer(request: httpx.Request) -> httpx.Response:
        status, response_headers = answers.pop(0)
        if status == 0:
            raise httpx.ConnectError("connection reset", request=request)
        return httpx.Response(status, headers=response_headers, json={"data": []})

    fake_archive(monkeypatch, answer)
    monkeypatch.setattr(acquire_module, "PAUSE_SECONDS", 1.0)
    monkeypatch.setattr(acquire_module.time, "sleep", waits.append)
    acquire_module.acquire_selection(tmp_path, selection(kinds=("submission",)))
    assert waits == [2.0, 9.0, 8.0, 16.0, acquire_module.PAUSE_SECONDS] and not answers
    answers[:] = [(404, {})]
    with pytest.raises(httpx.HTTPStatusError):
        acquire_module.acquire_selection(tmp_path / "other", selection(kinds=("submission",)))


def test_acquire_ignores_a_contact_email(tmp_path: Path, monkeypatch) -> None:
    seen = fake_archive(monkeypatch, lambda request: httpx.Response(200, json={"data": []}))
    acquire_module.acquire(tmp_path, acquire_module.SAMPLE, contact_email="someone@example.edu")
    assert seen and not any("@" in value for request in seen for value in request.headers.values())


def test_acquire_saves_a_copy_without_author_keys_under_a_url_that_says_so(tmp_path: Path, monkeypatch) -> None:
    """Every key named author* goes, at any depth (a crosspost's own item, a media embed), and
    any _meta key naming an author; text that mentions a user stays, being content."""
    item = {**comment("p3a0001", START + 5, "Thanks u/someone, the author was right."),
            "media": {"oembed": {"author_name": "A channel", "title": "Clip"}},
            "crosspost_parent_list": [{"id": "1vo0000", "author": "someone", "title": "Original"}],
            "_meta": {"retrieved_2nd_on": START + 129600, "original_author_deleted": True}}
    fake_archive(monkeypatch, lambda request: httpx.Response(200, json={"data": [item]}))
    acquire_module.acquire_selection(tmp_path, selection(kinds=("comment",)))
    capture = load_capture(tmp_path, page_name("comment", "worldnews", DAY, 1))
    [saved] = json.loads(capture.path.read_bytes())["data"]
    assert not [key for key in item if key.startswith("author") and key in saved]
    assert {key for key in item if not key.startswith("author")} == set(saved)
    assert saved["body"] == "Thanks u/someone, the author was right."
    assert saved["media"] == {"oembed": {"title": "Clip"}}
    assert saved["crosspost_parent_list"] == [{"id": "1vo0000", "title": "Original"}]
    assert saved["_meta"] == {"retrieved_2nd_on": START + 129600}
    assert "someone\"" not in capture.path.read_text() and '"A channel"' not in capture.path.read_text()
    # The sidecar names the derivation; the request itself stays as it was sent.
    assert capture.url == capture.requested_url + FILTERED == page_url("comment", "worldnews", START - 1) + FILTERED
    assert [record.payload["id"] for record in run(tmp_path, selection(kinds=("comment",))).records] == ["p3a0001"]


@pytest.mark.parametrize(("filtered", "url_says_filtered", "reason"), [
    (False, True, "invalid_artifact:author_keys"),
    (True, False, "invalid_artifact:not_a_filtered_copy"),
    (False, False, "invalid_artifact:not_a_filtered_copy"),
], ids=["author_keys", "bare_url", "as_the_api_serves_it"])
def test_a_page_that_is_not_a_filtered_copy_is_refused(
    tmp_path: Path, filtered: bool, url_says_filtered: bool, reason: str,
) -> None:
    """A page still holding an author key, or a filtered page under the bare API URL, which
    serves other bytes, is a Gap: an unfiltered capture never enters."""
    items = [submission("1voa000", START + 5)]
    url = page_url("submission", "worldnews", START - 1)
    body = json.dumps({"data": [without_authors(item) for item in items] if filtered else items}).encode()
    record_capture(tmp_path, page_name("submission", "worldnews", DAY, 1), url, body,
                   captured_at=CAPTURED, final_url=url + FILTERED if url_says_filtered else None)
    result = run(tmp_path, selection(kinds=("submission",)))
    assert not result.records and [gap.reason for gap in result.gaps] == [reason]


def test_removing_author_keys_changes_no_record(tmp_path: Path) -> None:
    """The Records of a filtered page equal what the same items, author keys included, give."""
    posts, comments = sample_items()
    result = run(tmp_path, write_sample(tmp_path))
    expected = {}
    for kind, items in (("submission", posts), ("comment", comments)):
        capture = load_capture(tmp_path, page_name(kind, "worldnews", DAY, 1))
        for item in items:
            assert any(key.startswith("author") for key in item)
            try:
                record = _record(item, kind, "worldnews", capture)
            except ValueError:                       # deleted, removed or a Gap, filtered or not
                continue
            expected[record.record_id] = record
    assert {record.record_id: record for record in result.records} == expected


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: submissions (link and self posts) and comments.
    tests/adapters/test_registry.py checks that they read as SPEC.shape declares and that each
    filter field holds the type its catalog entry declares."""
    return list(run(tmp_path, write_sample(tmp_path)).records)
