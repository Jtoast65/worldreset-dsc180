"""Reddit submissions through the Arctic Shift archive: Records, Available-at, Gaps and leakage
checks from small synthetic API pages.

The leakage checks are numbered as in the Source study (T1, T2, T3): the gate is the creation or
edit time and never later state; the payload is an allowlist; fields that change after posting
(score, flair, the counts and flags of the archive's second fetch) cannot change a Record, and
text only that fetch holds is never replayed. The time rule holds for any year: an item the
archive captured months late keeps its exact time, and an edit time must lie between creation
and retrieval. The page chain, the selection and acquisition, which both Reddit Sources share,
are tested in test_reddit_archive.py; comments in test_reddit_comment_bundles.py.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from arctic_shift_pages import (
    DAY,
    GONE,
    NEXT,
    START,
    at,
    fake_archive,
    page_url,
    selection,
    submission,
    write_page,
)

from worldreset.adapters._reddit.items import PAYLOAD_KEYS, parse_item
from worldreset.adapters._reddit.pages import page_name
from worldreset.adapters.capture import load_capture
from worldreset.adapters.reddit_submissions import acquire as acquire_module
from worldreset.adapters.reddit_submissions.adapter import RedditSubmissionsAdapter
from worldreset.core.models import Record
from worldreset.core.time_rules import end_of_day

ROOT = Path(__file__).resolve().parents[2]


def sample_items() -> list[dict[str, Any]]:
    """A link post, a self post and a self post edited before the archive captured it."""
    return [submission("1voa000", START, title="Ceasefire talks resume in Doha &amp; Cairo"),
            submission("1vob000", START + 600, title="Daily discussion",
                       selftext="Rules &gt; read them &amp; post here.", link=None),
            submission("1voc000", START + 7200, title="Grain corridor reopens",
                       selftext="Edited with a source.", link=None, edited=START + 7500.0,
                       retrieved=START + 7600)]


def write_sample(raw_root: Path) -> dict[str, Any]:
    """One subreddit-day: a page of submissions (the registry's manifest contract runs the
    Adapter over it)."""
    write_page(raw_root, "submission", sample_items())
    return selection()


def run(root: Path, chosen: dict[str, Any] | None = None):
    return RedditSubmissionsAdapter(root, chosen or selection()).run(run_id="test")


def by_id(records) -> dict[str, Record]:
    return {record.payload["fullname"]: record for record in records}


# --- Available-at ------------------------------------------------------------------------------

def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    result = run(tmp_path, write_sample(tmp_path))
    records = by_id(result.records)
    assert sorted(records) == ["t3_1voa000", "t3_1vob000", "t3_1voc000"]
    post = records["t3_1voa000"]
    assert post.record_id == "reddit-submissions:t3_1voa000:created"
    assert (post.logical_key, post.vintage_key, post.native_order) == ("t3_1voa000", "created", START)
    assert post.available_at == at(START)
    assert (post.availability.precision, post.availability.basis) == ("exact", "source_declared_time")
    assert post.availability.reference == (page_url("submission", "worldnews", START - 1)
                                           + "#without=author*;id=t3_1voa000;created_utc=1786752000")
    assert (post.archetype, post.payload_kind) == ("text_documents", "submission")
    assert post.license_tag == "reddit-user-content:arctic-shift-archive:no-license-stated"
    assert post.provenance["raw_locator"] == page_name("submission", "worldnews", DAY, 1)
    assert result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")
    assert result.manifest.discovery_cursor == "2026-08-15"
    assert result.manifest.counts.expected_records is None


def test_an_edited_submission_is_a_version_gated_at_its_edit_time(tmp_path: Path) -> None:
    """The archived text of an edited item is its edited version: visible from the edit time."""
    result = run(tmp_path, write_sample(tmp_path))
    edited = by_id(result.records)["t3_1voc000"]
    assert edited.record_id == f"reddit-submissions:t3_1voc000:edited-{START + 7500}"
    assert edited.available_at == at(START + 7500)
    assert (edited.vintage_key, edited.native_order) == (f"edited-{START + 7500}", START + 7500)
    assert edited.payload["edited_at"] == at(START + 7500).isoformat()
    assert edited.payload["created_utc"] == at(START + 7200).isoformat()
    assert f"edited={START + 7500}" in edited.availability.reference
    assert result.manifest.extras["edited_when_archived"] == 1


@pytest.mark.parametrize(("edited", "retrieved", "reason"), [
    (START + 100.0, START + 600, "edit_time_inconsistent:before_created"),
    (START + 700.0, START + 600, "edit_time_inconsistent:after_retrieved"),
    (START + 550.0, None, "invalid_item:retrieved_on"),
    (True, START + 600, "edited_without_time"),
], ids=["before_created", "after_retrieved", "no_retrieved_on", "edited_true"])
def test_an_edit_time_outside_creation_and_retrieval_is_a_gap(
    tmp_path: Path, edited: object, retrieved: int | None, reason: str,
) -> None:
    """The archived text is the version the archive retrieved, so its edit lies between the
    item's creation and that retrieval; any other edit time cannot be trusted, nor can a
    creation time it contradicts. ``edited: true`` says the text changed but not when."""
    item = submission("1voa000", START + 500, edited=edited, retrieved=retrieved)
    if retrieved is None:
        del item["retrieved_on"]
    write_page(tmp_path, "submission", [item, submission("1vob000", START + 800)])
    result = run(tmp_path)
    assert [record.payload["id"] for record in result.records] == ["1vob000"]
    assert [(gap.locator, gap.reason) for gap in result.gaps] == [("t3_1voa000", reason)]
    assert result.manifest.counts.raw_only_rows == 1
    assert result.manifest.complete_coverage_frontier is None      # the day is not complete


@pytest.mark.parametrize("edited", [START + 500, START + 600], ids=["at_creation", "at_retrieval"])
def test_an_edit_at_either_end_of_the_span_is_kept(tmp_path: Path, edited: int) -> None:
    write_page(tmp_path, "submission", [submission("1voa000", START + 500, edited=edited,
                                                   retrieved=START + 600)])
    [record] = run(tmp_path).records
    assert record.available_at == at(edited)


def test_an_item_without_an_edited_field_is_a_gap(tmp_path: Path) -> None:
    item = submission("1voa000", START + 500)
    del item["edited"]
    write_page(tmp_path, "submission", [item])
    result = run(tmp_path)
    assert not result.records and [gap.reason for gap in result.gaps] == ["invalid_item:edited"]


def test_a_submission_removed_or_hidden_at_capture_gives_no_record(tmp_path: Path) -> None:
    """What the archive's first fetch saw removed gives no Record: a link post has no body to say
    so, but its removed_by_category is the first fetch's. Text the second fetch restored, about
    36 h later, was public from a time nothing records."""
    removed_link = {**submission("1voa000", START + 10), "removed_by_category": "moderator"}
    restored_post = {**submission("1vob000", START + 20, selftext="Back after review.", link=None),
                     "removed_by_category": "reddit",
                     "_meta": {"was_initially_deleted": True, "removal_type": "reddit",
                               "is_edited": True, "retrieved_2nd_on": START + 129620}}
    deleted_self = submission("1voc000", START + 30, selftext="[deleted]", link=None)
    write_page(tmp_path, "submission", [removed_link, restored_post, deleted_self,
                                        submission("1vod000", START + 50)])
    result = run(tmp_path)
    assert {record.logical_key: record.available_at for record in result.records} == {
        "t3_1vod000": at(START + 50)}
    assert (result.manifest.extras["deleted_or_removed"], result.manifest.extras["restored_later"]) == (2, 1)
    assert not result.gaps and result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")


def test_a_late_captured_day_keeps_exact_times(tmp_path: Path) -> None:
    """2019-06-15, archived about 108 days later: a post as posted opens at creation, one edited
    before the capture at its edit time."""
    day, start = date(2019, 6, 15), 1560556800                    # 2019-06-15T00:00:00Z
    late = start + 108 * 86400
    write_page(tmp_path, "submission", [
        submission("bzxam2", start + 917, subreddit="CredibleDefense", retrieved=late),
        submission("bzxb00", start + 79078, subreddit="CredibleDefense", selftext="Edited later.",
                   link=None, edited=start + 79339, retrieved=late),
    ], subreddit="CredibleDefense", day=day)
    result = run(tmp_path, selection(subreddits=("CredibleDefense",), start=day, end=day))
    assert {record.record_id: record.available_at for record in result.records} == {
        "reddit-submissions:t3_bzxam2:created": at(start + 917),
        f"reddit-submissions:t3_bzxb00:edited-{start + 79339}": at(start + 79339)}


def test_t1_available_at_is_the_edit_time_or_created_utc_and_never_before_creation(tmp_path: Path) -> None:
    raw = {f"t3_{item['id']}": item for item in sample_items()}
    records = run(tmp_path, write_sample(tmp_path)).records
    for record in records:
        item = raw[record.logical_key]
        opens = item["created_utc"] if item["edited"] is False else item["edited"]
        assert record.available_at == datetime.fromtimestamp(opens, UTC), record.record_id
        assert item["created_utc"] <= opens <= item["retrieved_on"]
    assert len(records) == 3


def test_a_fractional_edit_time_keeps_its_microseconds_and_rounds_the_version_up(tmp_path: Path) -> None:
    write_page(tmp_path, "submission", [submission("1voa000", START + 500, edited=START + 750.25,
                                                   retrieved=START + 900)])
    [record] = run(tmp_path).records
    assert record.available_at == at(START + 750) + timedelta(microseconds=250000)
    assert (record.vintage_key, record.native_order) == (f"edited-{START + 751}", START + 751)
    assert f"edited={START + 750.25}" in record.availability.reference


def test_day_boundaries_are_utc_and_items_outside_the_day_are_not_emitted(tmp_path: Path) -> None:
    write_page(tmp_path, "submission", [submission("1voa000", START),
                                        submission("1voz000", NEXT - 1),
                                        submission("1vp0000", NEXT)])     # the next UTC day
    result = run(tmp_path)
    assert {record.payload["id"]: record.available_at for record in result.records} == {
        "1voa000": at(START), "1voz000": datetime(2026, 8, 15, 23, 59, 59, tzinfo=UTC)}
    assert result.manifest.extras["outside_window"] == 1 and not result.gaps
    assert result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")


def test_a_missing_day_is_a_gap_and_the_frontier_ends_the_day_before(tmp_path: Path) -> None:
    write_page(tmp_path, "submission", [submission("1voa000", START + 5)])
    result = run(tmp_path, selection(end=DAY + timedelta(days=1)))
    [gap] = result.gaps
    assert gap.reason == "capture_unavailable:FileNotFoundError"
    assert gap.locator == page_name("submission", "worldnews", DAY + timedelta(days=1), 1)
    assert result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")
    assert result.manifest.discovery_cursor == "2026-08-16"


def test_parts_read_their_own_streams_and_a_window_needs_contiguous_days(tmp_path: Path) -> None:
    """One run reads one subreddit on two days and another on one; the run states a frontier
    only when every subreddit covers the same contiguous days."""
    write_page(tmp_path, "submission", [submission("1voa000", START + 5, subreddit="CredibleDefense")],
               subreddit="CredibleDefense")
    write_page(tmp_path, "submission", [submission("1vob000", START + 7)])
    parts = {"parts": [selection(subreddits=("CredibleDefense",)), selection()]}
    result = run(tmp_path, parts)
    assert sorted(record.record_id for record in result.records) == [
        "reddit-submissions:t3_1voa000:created", "reddit-submissions:t3_1vob000:created"]
    assert not result.gaps and result.manifest.complete_coverage_frontier == end_of_day(DAY, "UTC")
    # One subreddit covers a day the other does not: the end of that day would claim r/worldnews
    # complete, which was not read, so there is no frontier.
    write_page(tmp_path, "submission", [], subreddit="CredibleDefense", day=DAY + timedelta(days=1))
    uneven = {"parts": [selection(subreddits=("CredibleDefense",), end=DAY + timedelta(days=1)), selection()]}
    result = run(tmp_path, uneven)
    assert len(result.records) == 2 and not result.gaps
    assert result.manifest.complete_coverage_frontier is None
    assert result.manifest.discovery_cursor == (DAY + timedelta(days=1)).isoformat()


# --- leakage checks --------------------------------------------------------------------------------

def _keys(value: Any) -> set[str]:
    """Every key of a payload, nested ones included."""
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _keys(item)}
    return set()


def test_t2_payloads_hold_only_allowlisted_keys(tmp_path: Path) -> None:
    result = run(tmp_path, write_sample(tmp_path))
    for record in result.records:
        assert _keys(record.payload) <= PAYLOAD_KEYS, record.record_id
        assert record.payload["text"].strip() not in GONE
        assert record.payload["kind"] == record.payload_kind == "submission"
    forbidden = {"score", "ups", "downs", "upvote_ratio", "num_comments", "author",
                 "author_fullname", "link_flair_text", "author_flair_text", "over_18", "locked",
                 "stickied", "distinguished", "retrieved_on", "_meta", "removal_reason"}
    assert not forbidden & PAYLOAD_KEYS
    assert "someone" not in json.dumps([record.payload for record in result.records])


def test_html_entities_are_unescaped(tmp_path: Path) -> None:
    records = by_id(run(tmp_path, write_sample(tmp_path)).records)
    assert records["t3_1voa000"].payload["title"] == "Ceasefire talks resume in Doha & Cairo"
    assert records["t3_1vob000"].payload["text"] == "Rules > read them & post here."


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
    write_page(tmp_path / "after", "submission", [{**item, **change} for item in sample_items()])
    after = run(tmp_path / "after").records
    assert [record.record_id for record in after] == [record.record_id for record in before]
    assert [_content(record) for record in after] == [_content(record) for record in before]


def test_link_and_self_posts_and_their_urls(tmp_path: Path) -> None:
    records = by_id(run(tmp_path, write_sample(tmp_path)).records)
    post, self_post = records["t3_1voa000"], records["t3_1vob000"]
    assert (post.payload["thread_id"], post.payload["url"], post.payload["domain"],
            post.payload["is_self"]) == ("1voa000", "https://apnews.com/article/doha", "apnews.com", False)
    assert post.payload["text"] == "" and self_post.payload["is_self"] is True
    assert self_post.payload["domain"] == "self.worldnews"
    assert post.payload["permalink_url"] == "https://www.reddit.com/r/worldnews/comments/1voa000/x/"
    assert "parent_id" not in post.payload


def test_removing_author_keys_changes_no_record(tmp_path: Path) -> None:
    """The Records of a filtered page equal what the same items, author keys included, give."""
    result = run(tmp_path, write_sample(tmp_path))
    capture = load_capture(tmp_path, page_name("submission", "worldnews", DAY, 1))
    expected = set()
    for item in sample_items():
        assert any(key.startswith("author") for key in item)
        parsed = parse_item(item, "submission", "worldnews", capture)
        expected.add((parsed.fullname, parsed.vintage, parsed.available_at, json.dumps(parsed.payload)))
    assert {(record.logical_key, record.vintage_key, record.available_at, json.dumps(record.payload))
            for record in result.records} == expected


# --- acquisition ---------------------------------------------------------------------------------

def test_acquire_asks_only_for_submissions_and_ignores_a_contact_email(tmp_path: Path, monkeypatch) -> None:
    seen = fake_archive(monkeypatch, lambda request: httpx.Response(200, json={"data": []}))
    acquire_module.acquire(tmp_path, acquire_module.SAMPLE, contact_email="someone@example.edu")
    assert seen and all("/api/posts/search" in str(request.url) for request in seen)
    assert not any("@" in value for request in seen for value in request.headers.values())
    # One request per stream of the sample: 1 + 2 x 2 + 1 subreddit-days.
    assert len(seen) == 6


def test_the_committed_sample_is_the_sample_selection() -> None:
    """samples/reddit-submissions/ came from SAMPLE; its selection.json says so."""
    committed = json.loads((ROOT / "samples" / "reddit-submissions" / "selection.json").read_text())
    assert committed == acquire_module.SAMPLE


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: link and self posts, one edited.
    tests/adapters/test_registry.py checks that they read as SPEC.shape declares and that each
    filter field holds the type its catalog entry declares."""
    return list(run(tmp_path, write_sample(tmp_path)).records)
