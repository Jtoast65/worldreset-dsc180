"""Reddit comment bundles through the Arctic Shift archive: the hourly 16k rule, bundle Records,
comment-level Gaps and leakage checks from small synthetic API pages.

Each comment is read under the rules both Reddit Sources share (its creation or edit time, the
gone rules, the payload allowlist; test_reddit_archive.py tests the pages themselves). The
comments are then bundled by thread and by the UTC day of their Available-at: one open bundle
per (thread, day) closes at the first hour end at which it holds 16,000 characters, else at the
end of the day, and a closed bundle over 32,000 characters is cut into pieces of whole comments.
The rule is causal: removing every comment available after a time T changes no bundle Record
visible at T. Leakage checks as in the Source study: T2 (the payload holds no author or score),
T3 (fields that change after posting cannot change a bundle), T5 (a reply is never older than
its parent).
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from arctic_shift_pages import DAY, GONE, START, at, comment, fake_archive, selection, write_page

from worldreset.adapters.reddit_comment_bundles import acquire as acquire_module
from worldreset.adapters.reddit_comment_bundles.adapter import (
    BUNDLE_KEYS,
    RedditCommentBundlesAdapter,
)
from worldreset.adapters.reddit_comment_bundles.bundles import CLOSE_AT_CHARS, MAX_PIECE_CHARS
from worldreset.core.models import Record
from worldreset.core.time_rules import end_of_day

ROOT = Path(__file__).resolve().parents[2]
DAY_END = end_of_day(DAY, "UTC")
HOUR = 3600


def sample_items() -> list[dict[str, Any]]:
    """A comment on each of two threads, an edited reply the archive captured 108 days late, a
    reply edited with no time, and one deleted and one removed comment."""
    return [comment("p3a0001", START + 60, "Talks resumed &quot;without preconditions&quot;."),
            comment("p3a0002", START + 700, "Sticky notes", thread="1vob000"),
            comment("p3a0003", START + 900, "Source: the ministry.",
                    parent="t1_p3a0001", edited=START + 4000.0, retrieved=START + 108 * 86400),
            comment("p3a0004", START + 1000, "[deleted]"),
            comment("p3a0005", START + 1100, "[removed]", thread="1vob000"),
            comment("p3a0006", START + 1200, "Edited, time unknown", edited=True)]


def write_sample(raw_root: Path) -> dict[str, Any]:
    """One subreddit-day: a page of comments (the registry's manifest contract runs the Adapter
    over it)."""
    write_page(raw_root, "comment", sample_items())
    return selection()


def run(root: Path, chosen: dict[str, Any] | None = None):
    return RedditCommentBundlesAdapter(root, chosen or selection()).run(run_id="test")


def by_key(records) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def talk(cid: str, created: int, size: int, *, thread: str = "1voa000", **options: Any) -> dict[str, Any]:
    """A comment whose text is ``size`` characters long, its id first so a test can find it."""
    return comment(cid, created, (f"{cid} " + "lorem ipsum " * (size // 12 + 1))[:size],
                   thread=thread, **options)


def bundles(root: Path, items: list[dict[str, Any]], *, days: int = 1) -> list[Record]:
    """The bundle Records of comments of r/worldnews on DAY (and the days after it, ``days`` in
    all), each day's comments saved as one page."""
    for offset in range(days):
        day = DAY + timedelta(days=offset)
        start = int(datetime.combine(day, time(), UTC).timestamp())
        write_page(root, "comment", [item for item in items if start <= item["created_utc"] < start + 86400],
                   day=day)
    result = run(root, selection(end=DAY + timedelta(days=days - 1)))
    assert not result.gaps, result.gaps
    return list(result.records)


def held(record: Record) -> list[str]:
    """The ids, without "t1_", of the comments a bundle holds, in order."""
    return [fullname.removeprefix("t1_") for fullname in record.payload["comment_ids"]]


# --- bundle Records ---------------------------------------------------------------------------

def test_bundle_records_open_at_their_close_time_and_hold_their_comments(tmp_path: Path) -> None:
    result = run(tmp_path, write_sample(tmp_path))
    records = by_key(result.records)
    assert sorted(records) == ["t3_1voa000:2026-08-15:1", "t3_1vob000:2026-08-15:1"]
    bundle = records["t3_1voa000:2026-08-15:1"]
    assert bundle.record_id == "reddit-comment-bundles:t3_1voa000:2026-08-15:1"
    assert (bundle.archetype, bundle.payload_kind, bundle.vintage_key, bundle.native_order) == (
        "text_documents", "comment_bundle", "hourly-16k", None)
    # Under 16,000 characters all day: it closes at the end of the UTC day.
    assert bundle.available_at == DAY_END
    assert bundle.payload == {
        "subreddit": "worldnews", "thread_id": "t3_1voa000", "day": "2026-08-15", "piece": 1,
        "comment_ids": ["t1_p3a0001", "t1_p3a0003"],
        "first_comment_at": at(START + 60).isoformat(), "last_comment_at": at(START + 4000).isoformat(),
        "thread_url": "https://www.reddit.com/r/worldnews/comments/1voa000/",
        "text": "[t1_p3a0001 · 2026-08-15 00:01:00 UTC · reply to t3_1voa000]\n"
                'Talks resumed "without preconditions".\n\n'
                "[t1_p3a0003 · 2026-08-15 01:06:40 UTC · edited, posted 2026-08-15 00:15:00 UTC · "
                "reply to t1_p3a0001]\nSource: the ministry."}
    assert (bundle.availability.precision, bundle.availability.basis) == ("exact", "source_declared_time")
    assert bundle.availability.reference.startswith(
        "bundle close time under the hourly 16k rule (end of its UTC day): 2026-08-15T23:59:59.999999+00:00;")
    assert "#without=author*" in bundle.availability.reference
    assert [page["raw_locator"] for page in bundle.provenance["pages"]] == [
        "comments/worldnews/2026-08-15/page-0001.json"]
    assert bundle.license_tag == "reddit-user-content:arctic-shift-archive:no-license-stated"
    assert result.manifest.extras["comments_bundled"] == 3
    assert result.manifest.extras["bundles_closed"] == {"at_hour_end": 0, "at_day_end": 2}
    assert result.manifest.discovery_cursor == "2026-08-15"


def test_comment_level_gaps_and_counts_are_those_of_each_comment(tmp_path: Path) -> None:
    """A comment marked edited with no time is a Gap that blocks its day; deleted and removed
    comments are only counted; an edited one is bundled at its edit time and counted."""
    result = run(tmp_path, write_sample(tmp_path))
    assert [(gap.locator, gap.reason) for gap in result.gaps] == [("t1_p3a0006", "edited_without_time")]
    assert result.manifest.counts.raw_only_rows == 1
    assert result.manifest.complete_coverage_frontier is None
    extras = result.manifest.extras
    assert (extras["deleted_or_removed"], extras["restored_later"], extras["edited_when_archived"]) == (2, 0, 1)
    assert not [gap for gap in result.gaps if "deleted" in gap.reason or "removed" in gap.reason]


@pytest.mark.parametrize(("edited", "retrieved", "reason"), [
    (START + 100.0, START + 600, "edit_time_inconsistent:before_created"),
    (START + 700.0, START + 600, "edit_time_inconsistent:after_retrieved"),
], ids=["before_created", "after_retrieved"])
def test_an_edit_time_outside_creation_and_retrieval_is_a_gap(
    tmp_path: Path, edited: float, retrieved: int, reason: str,
) -> None:
    write_page(tmp_path, "comment", [comment("p3a0001", START + 500, "x", edited=edited, retrieved=retrieved),
                                     comment("p3a0002", START + 800, "y")])
    result = run(tmp_path)
    assert [held(record) for record in result.records] == [["p3a0002"]]
    assert [(gap.locator, gap.reason) for gap in result.gaps] == [("t1_p3a0001", reason)]


def test_a_comment_removed_or_hidden_at_capture_is_in_no_bundle(tmp_path: Path) -> None:
    """Text the archive's second fetch restored, about 36 h later, was public from a time
    nothing records. Text deleted only after the capture is kept, at its creation time."""
    restored = {**comment("p3a0001", START + 30, "Approved later."),
                "_meta": {"was_initially_deleted": True, "removal_type": "removed",
                          "is_edited": True, "retrieved_2nd_on": START + 129630}}
    deleted_later = {**comment("p3a0002", START + 40, "Deleted a week later."),
                     "_meta": {"was_deleted_later": True, "removal_type": "deleted",
                               "retrieved_2nd_on": START + 129640}}
    write_page(tmp_path, "comment", [restored, deleted_later, comment("p3a0003", START + 50, "[removed]")])
    result = run(tmp_path)
    assert [held(record) for record in result.records] == [["p3a0002"]]
    assert (result.manifest.extras["deleted_or_removed"], result.manifest.extras["restored_later"]) == (1, 1)
    assert not result.gaps and result.manifest.complete_coverage_frontier == DAY_END


def test_a_late_captured_day_keeps_exact_times_and_lacks_only_deleted_comments(tmp_path: Path) -> None:
    """2019-06-15, archived 108 days later (as Arctic Shift holds r/CredibleDefense that day):
    a text as posted is bundled at its creation, one edited before the capture at its edit time,
    one marked edited with no time is a Gap, and a deleted one is in no bundle."""
    day, start = date(2019, 6, 15), 1560556800                    # 2019-06-15T00:00:00Z
    late = start + 108 * 86400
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
    [bundle] = result.records
    assert (bundle.record_id, bundle.available_at) == (
        "reddit-comment-bundles:t3_bzxam2:2019-06-15:1", end_of_day(day, "UTC"))
    assert held(bundle) == ["er6udld", "era4pmo"]
    assert (bundle.payload["first_comment_at"], bundle.payload["last_comment_at"]) == (
        at(start + 917).isoformat(), at(start + 79339).isoformat())
    assert [(gap.locator, gap.reason) for gap in result.gaps] == [("t1_era5000", "edited_without_time")]
    assert result.manifest.extras["deleted_or_removed"] == 1
    assert result.manifest.extras["edited_when_archived"] == 1


# --- the hourly 16k rule ----------------------------------------------------------------------

def test_a_bundle_closes_at_the_first_hour_end_at_which_it_holds_16000_characters(tmp_path: Path) -> None:
    """12,000 characters by 01:00 stay open; 18,000 by 02:00 close at 02:00. A comment visible
    at 02:00:00 exactly was not visible before it: it opens the next bundle, which closes at
    the end of the day with what is left."""
    records = bundles(tmp_path, [talk("p3c0001", START + 600, 6000), talk("p3c0002", START + 1200, 6000),
                                 talk("p3c0003", START + 5400, 6000), talk("p3c0004", START + 2 * HOUR, 500),
                                 talk("p3c0005", START + 15 * HOUR, 500)])
    assert [(record.payload["piece"], record.available_at, held(record)) for record in records] == [
        (1, at(START + 2 * HOUR), ["p3c0001", "p3c0002", "p3c0003"]),
        (2, DAY_END, ["p3c0004", "p3c0005"])]
    assert len(records[0].payload["text"]) >= CLOSE_AT_CHARS
    assert "(hour end, holding 16,000 characters or more): 2026-08-15T02:00:00+00:00" in \
        records[0].availability.reference


def test_exactly_16000_characters_close_and_one_fewer_do_not(tmp_path: Path) -> None:
    """The size is the length of the bundle's text, header lines included."""
    def exact(cid: str, created: int, thread: str, length: int) -> dict[str, Any]:
        clock = at(created).strftime("%Y-%m-%d %H:%M:%S UTC")
        header = f"[t1_{cid} · {clock} · reply to t3_{thread}]\n"
        return talk(cid, created, length - len(header), thread=thread)

    records = bundles(tmp_path, [exact("p3c0001", START + 1800, "1voa000", CLOSE_AT_CHARS),
                                 exact("p3c0002", START + 1800, "1vob000", CLOSE_AT_CHARS - 1)])
    assert {record.payload["thread_id"]: (len(record.payload["text"]), record.available_at)
            for record in records} == {"t3_1voa000": (16000, at(START + HOUR)),
                                       "t3_1vob000": (15999, DAY_END)}


def test_a_closed_bundle_over_32000_characters_is_cut_into_pieces_of_whole_comments(tmp_path: Path) -> None:
    items = [talk(f"p3c{n:04d}", START + 60 * n, 6000) for n in range(1, 13)]
    records = bundles(tmp_path, items)
    assert [record.payload["piece"] for record in records] == [1, 2, 3]
    assert all(record.available_at == at(START + HOUR) for record in records)
    assert all(len(record.payload["text"]) <= MAX_PIECE_CHARS for record in records)
    # Consecutive whole comments, none lost, in order; a fuller piece would pass 32,000.
    assert [comment for record in records for comment in held(record)] == [item["id"] for item in items]
    assert [len(held(record)) for record in records] == [5, 5, 2]
    for record in records:
        for item in items:
            assert (item["body"] in record.payload["text"]) == (item["id"] in held(record))


def test_a_single_comment_over_32000_characters_is_a_piece_alone(tmp_path: Path) -> None:
    huge = talk("p3c0002", START + 600, 40000)
    records = bundles(tmp_path, [talk("p3c0001", START + 300, 1000), huge, talk("p3c0003", START + 900, 1000)])
    assert [(held(record), record.available_at) for record in records] == [
        (["p3c0001"], at(START + HOUR)), (["p3c0002"], at(START + HOUR)), (["p3c0003"], at(START + HOUR))]
    # Whole: a comment is never split, so this piece is longer than the cap.
    assert records[1].payload["text"].endswith("\n" + huge["body"])
    assert len(records[1].payload["text"]) > MAX_PIECE_CHARS


def test_what_is_left_closes_at_the_end_of_the_day(tmp_path: Path) -> None:
    """A comment in the last hour, after an earlier close, and a quiet thread: both close at
    23:59:59.999999, even holding more than 16,000 characters."""
    records = bundles(tmp_path, [talk("p3c0001", START + 600, 17000), talk("p3c0002", START + 23 * HOUR + 5, 17000),
                                 talk("p3c0003", START + 300, 200, thread="1vob000")])
    assert [(record.payload["thread_id"], held(record), record.available_at) for record in records] == [
        ("t3_1voa000", ["p3c0001"], at(START + HOUR)),
        ("t3_1voa000", ["p3c0002"], DAY_END),
        ("t3_1vob000", ["p3c0003"], DAY_END)]
    assert records[1].payload["piece"] == 2
    assert "(end of its UTC day)" in records[1].availability.reference


def test_a_comment_belongs_to_the_day_of_its_available_at(tmp_path: Path) -> None:
    """A comment posted at 23:58 and edited at 00:03 the next day became visible the next day:
    it is bundled there, not in the day it was posted and read under."""
    next_start = START + 86400
    records = bundles(tmp_path, [talk("p3c0001", START + 86280, 300, edited=next_start + 180,
                                      retrieved=next_start + 600),
                                 talk("p3c0002", START + 86399, 300),
                                 talk("p3c0003", next_start + 3600, 300)], days=2)
    assert [(record.logical_key, held(record)) for record in records] == [
        ("t3_1voa000:2026-08-15:1", ["p3c0002"]),
        ("t3_1voa000:2026-08-16:1", ["p3c0001", "p3c0003"])]
    assert records[1].available_at == end_of_day(DAY + timedelta(days=1), "UTC")
    assert "[t1_p3c0001 · 2026-08-16 00:03:00 UTC · edited, posted 2026-08-15 23:58:00 UTC" in \
        records[1].payload["text"]


def test_one_thread_on_two_days_makes_two_bundles(tmp_path: Path) -> None:
    records = bundles(tmp_path, [talk("p3c0001", START + 10 * HOUR, 300),
                                 talk("p3c0002", START + 86400 + 10 * HOUR, 300)], days=2)
    assert [(record.record_id, record.available_at, held(record)) for record in records] == [
        ("reddit-comment-bundles:t3_1voa000:2026-08-15:1", DAY_END, ["p3c0001"]),
        ("reddit-comment-bundles:t3_1voa000:2026-08-16:1", end_of_day(DAY + timedelta(days=1), "UTC"),
         ["p3c0002"])]


def test_a_comment_that_opens_on_a_day_not_selected_is_counted_not_bundled(tmp_path: Path) -> None:
    """Its bundle is one of a day this run does not build; a run naming both days bundles it."""
    write_page(tmp_path, "comment", [talk("p3c0001", START + 86280, 300, edited=START + 86400 + 180,
                                          retrieved=START + 86400 + 600),
                                     talk("p3c0002", START + 600, 300)])
    result = run(tmp_path)
    assert [held(record) for record in result.records] == [["p3c0002"]]
    assert result.manifest.extras["opens_outside_selection"] == 1 and not result.gaps


def busy_threads() -> list[dict[str, Any]]:
    """Two busy threads and a quiet one over two days: hour-end closes, cuts, day-end closes, a
    comment edited across midnight, and comments sharing a second."""
    items: list[dict[str, Any]] = []
    for n in range(90):
        offset = (n * 1931) % 86400                        # spread over the day, not in order
        items.append(talk(f"p3d{n:04d}", START + offset, 900 + (n * 397) % 5200, thread="1voa000"))
        items.append(talk(f"p3e{n:04d}", START + 86400 + offset, 700 + (n * 211) % 9000, thread="1voa000"))
    items += [talk(f"p3f{n:04d}", START + 7 * HOUR, 9000, thread="1vob000") for n in range(4)]   # one second
    items.append(talk("p3g0001", START + 86000, 2000, thread="1vob000", edited=START + 86400 + 900,
                      retrieved=START + 86400 + 1200))
    items.append(talk("p3g0002", START + 40000, 50000, thread="1voc000"))
    return items


def test_bundles_are_causal_removing_later_comments_changes_no_earlier_bundle(tmp_path: Path) -> None:
    """For every time T, the bundles visible at T are the same whether or not the comments
    available after T exist: same ids, texts, comments and times."""
    items = busy_threads()
    full = bundles(tmp_path / "all", items, days=2)
    assert len({record.available_at for record in full}) > 10
    assert any(record.payload["piece"] > 1 and record.available_at.minute == 0 for record in full)

    def visible(records: list[Record], cut: datetime) -> list[tuple[str, datetime, dict[str, Any]]]:
        return sorted((record.record_id, record.available_at, record.payload)
                      for record in records if record.available_at <= cut)

    def opens(item: dict[str, Any]) -> datetime:
        return at(item["created_utc"] if item["edited"] is False else item["edited"])

    cuts = sorted({record.available_at for record in full}
                  | {at(START + 5 * HOUR + 1), at(START + 86400 + 12 * HOUR - 1)})
    for index, cut in enumerate(cuts):
        known = [item for item in items if opens(item) <= cut]
        partial = bundles(tmp_path / f"until-{index}", known, days=2)
        assert visible(partial, cut) == visible(full, cut), cut


def test_bundles_never_lose_or_repeat_a_comment(tmp_path: Path) -> None:
    """Every comment is in exactly one piece, visible no earlier than the comment itself, and a
    piece passes 32,000 characters only when it is one comment."""
    items = busy_threads()
    records = bundles(tmp_path, items, days=2)
    bundled = [comment for record in records for comment in held(record)]
    assert sorted(bundled) == sorted(item["id"] for item in items)
    for record in records:
        first, last = (datetime.fromisoformat(record.payload[key]) for key in ("first_comment_at", "last_comment_at"))
        assert first <= last <= record.available_at
        assert len(record.payload["text"]) <= MAX_PIECE_CHARS or len(record.payload["comment_ids"]) == 1


# --- leakage checks --------------------------------------------------------------------------------

def test_t2_a_bundle_holds_no_author_score_or_deleted_body(tmp_path: Path) -> None:
    result = run(tmp_path, write_sample(tmp_path))
    for record in result.records:
        assert set(record.payload) == BUNDLE_KEYS, record.record_id
        assert not any(body in record.payload["text"] for body in GONE)
    assert "someone" not in json.dumps([record.payload for record in result.records])


def _content(record: Record) -> Record:
    """A Record without its provenance, which names the pages' bytes and so changes with them."""
    return replace(record, provenance={})


@pytest.mark.parametrize("change", [
    {"score": 99999, "ups": 99999, "controversiality": 1},
    {"author_flair_text": "Banned", "collapsed": True},
    {"_meta": {"retrieved_2nd_on": 1, "was_deleted_later": True, "is_edited": True}},
    {"retrieved_on": 1900000000},
    {"author": "[deleted]", "distinguished": "moderator", "stickied": True, "locked": True},
], ids=["score", "flair", "meta", "retrieved_on", "author_and_moderation"])
def test_t3_fields_that_change_after_posting_cannot_change_a_bundle(tmp_path: Path, change: dict) -> None:
    before = run(tmp_path / "before", write_sample(tmp_path / "before")).records
    write_page(tmp_path / "after", "comment", [{**item, **change} for item in sample_items()])
    after = run(tmp_path / "after").records
    assert [_content(record) for record in after] == [_content(record) for record in before]


def test_t5_a_reply_dated_before_its_parent_is_a_gap(tmp_path: Path) -> None:
    """A reply the archive dates before the comment it replies to is dropped, never bundled."""
    write_page(tmp_path, "comment", [comment("p3a0001", START + 400, "parent"),
                                     comment("p3a0002", START + 300, "reply", parent="t1_p3a0001"),
                                     comment("p3a0003", START + 500, "later reply", parent="t1_p3a0001")])
    result = run(tmp_path)
    assert [held(record) for record in result.records] == [["p3a0001", "p3a0003"]]
    assert [(gap.locator, gap.reason) for gap in result.gaps] == [("t1_p3a0002", "created_before_its_parent")]


# --- acquisition ---------------------------------------------------------------------------------

def test_acquire_asks_only_for_comments_and_ignores_a_contact_email(tmp_path: Path, monkeypatch) -> None:
    seen = fake_archive(monkeypatch, lambda request: httpx.Response(200, json={"data": []}))
    acquire_module.acquire(tmp_path, acquire_module.SAMPLE, contact_email="someone@example.edu")
    assert seen and all("/api/comments/search" in str(request.url) for request in seen)
    assert not any("@" in value for request in seen for value in request.headers.values())
    assert len(seen) == 3                               # one request per subreddit-day


def test_the_committed_sample_is_the_sample_selection() -> None:
    """samples/reddit-comment-bundles/ came from SAMPLE; its selection.json says so."""
    committed = json.loads((ROOT / "samples" / "reddit-comment-bundles" / "selection.json").read_text())
    assert committed == acquire_module.SAMPLE


def sample_records(tmp_path: Path) -> list[Record]:
    """Bundle Records the Adapter emits from the sample. tests/adapters/test_registry.py checks
    that they read as SPEC.shape declares and that each filter field holds its declared type."""
    return list(run(tmp_path, write_sample(tmp_path)).records)
