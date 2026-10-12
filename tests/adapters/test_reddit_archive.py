"""What both Reddit Sources share (``worldreset.adapters._reddit``): the selection, the page
chain and its Gaps, the filtered copy without author fields, and acquisition from the archive.

Each Source's own test file checks its Records: ``test_reddit_submissions.py`` (one Record per
submission) and ``test_reddit_comment_bundles.py`` (comments bundled per thread and UTC day).
Here the pages are read with ``read_streams`` alone, the step both Adapters start with.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from arctic_shift_pages import (
    CAPTURED,
    DAY,
    START,
    comment,
    fake_archive,
    page_url,
    selection,
    submission,
    write_page,
)

from worldreset.adapters._reddit import acquire as acquire_module
from worldreset.adapters._reddit.items import ArchivedItem
from worldreset.adapters._reddit.pages import FILTERED, page_name, read_streams, without_authors
from worldreset.adapters._reddit.selection import one_window, read_selection
from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun
from worldreset.core.time_rules import end_of_day


def read(root: Path, kind: str, chosen: dict[str, Any] | None = None) -> tuple[list[ArchivedItem], AdapterRun]:
    """The items ``read_streams`` keeps from the pages, and the run holding its Gaps and counts
    (with the window an Adapter declares for a one-window selection)."""
    chosen = chosen or selection()
    streams = read_selection(chosen)
    recorder = RunRecorder("reddit-test", "test-v1", run_id="test", selection=chosen, raw_root=root)
    if one_window(streams):
        recorder.window({day.isoformat(): end_of_day(day, "UTC") for day in sorted({d for d, _ in streams})})
    items, tally = read_streams(recorder, kind, streams)
    return items, recorder.finish(extras=tally.extras())


# --- pages ---------------------------------------------------------------------------------------

def test_a_full_last_page_means_the_chain_was_cut_short(tmp_path: Path) -> None:
    write_page(tmp_path, "comment", [comment(f"p3b{n:04d}", START + n, "text") for n in range(3)],
               limit=3)
    items, run = read(tmp_path, "comment")
    assert len(items) == 3
    assert [gap.reason for gap in run.gaps] == ["page_chain_truncated"]
    assert run.complete_coverage_frontier is None


def test_overlapping_pages_collapse_and_a_short_page_ends_the_chain(tmp_path: Path) -> None:
    """The archive's `after` is exclusive, so the next page restarts one second before the last
    item of the previous one and items sharing that second come twice."""
    first = [comment("p3b0001", START + 10, "a"), comment("p3b0002", START + 20, "b")]
    second = [comment("p3b0002", START + 20, "b"), comment("p3b0003", START + 20, "c")]
    write_page(tmp_path, "comment", first, limit=2)
    write_page(tmp_path, "comment", second + [comment("p3b0004", START + 30, "d")],
               number=2, after=START + 19, limit=4)
    items, run = read(tmp_path, "comment")
    assert sorted(item.payload["id"] for item in items) == ["p3b0001", "p3b0002", "p3b0003", "p3b0004"]
    assert run.duplicate_copies == 1
    assert run.complete_coverage_frontier == end_of_day(DAY, "UTC")
    # The kept copy is the first one read, from the first page.
    [repeated] = [item for item in items if item.fullname == "t1_p3b0002"]
    assert repeated.capture.locator == page_name("comment", "worldnews", DAY, 1)


def test_two_copies_of_one_version_that_disagree_are_a_gap(tmp_path: Path) -> None:
    """One version of one item must have one content, whichever page it was read from."""
    write_page(tmp_path, "comment", [comment("p3b0001", START + 10, "a"),
                                     comment("p3b0002", START + 20, "b")], limit=2)
    write_page(tmp_path, "comment", [comment("p3b0002", START + 20, "B, rewritten")],
               number=2, after=START + 19, limit=2)
    items, run = read(tmp_path, "comment")
    assert [item.payload["id"] for item in items] == ["p3b0001"]
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [("t1_p3b0002:created", "conflicting_native_identity")]


def test_a_page_that_skips_past_the_previous_page_is_a_gap(tmp_path: Path) -> None:
    """Starting the next page at the last item's own second would drop the items sharing it."""
    write_page(tmp_path, "comment", [comment("p3b0001", START + 10, "a"),
                                     comment("p3b0002", START + 20, "b")], limit=2)
    write_page(tmp_path, "comment", [comment("p3b0003", START + 30, "c")], number=2,
               after=START + 20, limit=2)
    items, run = read(tmp_path, "comment")
    assert [gap.reason for gap in run.gaps] == ["invalid_page:after_skips_items"]
    assert len(items) == 2


@pytest.mark.parametrize(("body", "reason"), [
    (b"<html>maintenance</html>", "invalid_page:not_json"),
    (b'{"error": "Timeout. Maybe slow down a bit"}', "invalid_page:no_data_list"),
])
def test_an_error_page_is_a_gap(tmp_path: Path, body: bytes, reason: str) -> None:
    write_page(tmp_path, "submission", [], body=body)
    items, run = read(tmp_path, "submission")
    assert [gap.reason for gap in run.gaps] == [reason] and not items


def test_a_page_for_another_subreddit_day_or_kind_is_a_gap(tmp_path: Path) -> None:
    """Each Source reads one kind: a comments page saved where submissions belong is refused."""
    cases = (("submission", page_url("submission", "news", START - 1)),                  # subreddit
             ("submission", page_url("submission", "worldnews", START - 1, before=START)),  # day
             ("comment", page_url("submission", "worldnews", START - 1)))                  # kind
    for index, (kind, url) in enumerate(cases):
        root = tmp_path / str(index)
        record_capture(root, page_name(kind, "worldnews", DAY, 1), url, b'{"data": []}',
                       captured_at=CAPTURED, final_url=url + FILTERED)
        _, run = read(root, kind)
        assert [gap.reason for gap in run.gaps] == ["invalid_page:url_not_this_stream"], url


def test_items_outside_the_day_are_counted_not_read(tmp_path: Path) -> None:
    write_page(tmp_path, "submission", [submission("1voa000", START), submission("1vp0000", START + 86400)])
    items, run = read(tmp_path, "submission")
    assert [item.payload["id"] for item in items] == ["1voa000"]
    assert run.extras["outside_window"] == 1 and not run.gaps


# --- the selection ----------------------------------------------------------------------------------

def test_any_day_is_accepted_and_a_malformed_selection_is_refused() -> None:
    assert read_selection(selection(start=date(2010, 3, 1), end=date(2010, 3, 2))) == [
        (date(2010, 3, 1), "worldnews"), (date(2010, 3, 2), "worldnews")]
    # Each Source reads one kind, so a part naming kinds (a selection of the former single
    # Reddit Source) is refused rather than read as something else.
    with pytest.raises(ValueError, match=r"unknown keys \['kinds'\]"):
        read_selection({**selection(), "kinds": ["submission"]})
    with pytest.raises(ValueError, match=r"unknown keys \['kinds'\]"):
        read_selection({"parts": [{**selection(), "kinds": ["comment"]}]})
    with pytest.raises(ValueError, match="subreddit"):
        read_selection(selection(subreddits=("../news",)))
    with pytest.raises(ValueError, match="distinct"):
        read_selection(selection(subreddits=("worldnews", "WorldNews")))
    with pytest.raises(ValueError, match="before 'start_day'"):
        read_selection(selection(start=DAY, end=DAY - timedelta(days=1)))
    with pytest.raises(ValueError, match="only inside them"):
        read_selection({"parts": [selection()], **selection()})
    with pytest.raises(ValueError, match="'parts' must list"):
        read_selection({"parts": []})
    with pytest.raises(ValueError, match="r/WorldNews on 2026-08-15 twice"):
        read_selection({"parts": [selection(), selection(subreddits=("WorldNews",))]})


def test_streams_are_ordered_by_day_and_a_window_needs_the_same_contiguous_days() -> None:
    later = DAY + timedelta(days=1)
    parts = {"parts": [selection(subreddits=("CredibleDefense",), end=later), selection()]}
    assert read_selection(parts) == [(DAY, "CredibleDefense"), (DAY, "worldnews"), (later, "CredibleDefense")]
    assert not one_window(read_selection(parts))                      # r/worldnews lacks a day
    assert one_window(read_selection({"parts": [selection(subreddits=("CredibleDefense",), end=later),
                                                selection(end=later)]}))
    gap = DAY + timedelta(days=3)
    assert not one_window(read_selection({"parts": [selection(), selection(start=gap, end=gap)]}))


# --- the filtered copy and acquisition ------------------------------------------------------------

def test_acquire_pages_through_a_day_without_any_personal_identifier(tmp_path: Path, monkeypatch) -> None:
    """acquire_selection() against a fake archive: pages restart one second before the last item,
    end at a short page, send a generic User-Agent, ask only for the kind given, and the pages
    read back complete."""
    items = {"submission": [submission(f"1vo{n:04d}", START + n // 2) for n in range(7)],
             "comment": [comment(f"p3c{n:04d}", START + 100 + n, "text") for n in range(4)]}

    def answer(request: httpx.Request) -> httpx.Response:
        query = dict(request.url.params)
        kind = "submission" if "/posts/" in request.url.path else "comment"
        chosen = [item for item in items[kind]
                  if int(query["after"]) < item["created_utc"] < int(query["before"])]
        return httpx.Response(200, json={"data": chosen[:int(query["limit"])]})

    requests = fake_archive(monkeypatch, answer)
    for kind, count in (("submission", 7), ("comment", 4)):
        root = tmp_path / kind
        before = len(requests)
        chosen = acquire_module.acquire_selection(root, selection(), kind, page_limit=3, max_pages=10)
        assert chosen == selection()
        assert json.loads((root / "selection.json").read_text()) == chosen
        asked = requests[before:]
        assert all(("/posts/" in request.url.path) == (kind == "submission") for request in asked)
        found, run = read(root, kind)
        assert len(found) == count and not run.gaps
        assert run.complete_coverage_frontier == end_of_day(DAY, "UTC")
    assert all(request.headers["User-Agent"] == "WorldReset-research" for request in requests)
    assert not any("@" in value for request in requests for value in request.headers.values())
    afters = [int(request.url.params["after"]) for request in requests if "/posts/" in request.url.path]
    assert afters[0] == START - 1 and afters[1] == START and len(afters) == 4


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
    acquire_module.acquire_selection(tmp_path, selection(), "submission")
    assert waits == [2.0, 9.0, 8.0, 16.0, acquire_module.PAUSE_SECONDS] and not answers
    answers[:] = [(404, {})]
    with pytest.raises(httpx.HTTPStatusError):
        acquire_module.acquire_selection(tmp_path / "other", selection(), "submission")


def test_acquire_saves_a_copy_without_author_keys_under_a_url_that_says_so(tmp_path: Path, monkeypatch) -> None:
    """Every key named author* goes, at any depth (a crosspost's own item, a media embed), and
    any _meta key naming an author; text that mentions a user stays, being content."""
    item = {**comment("p3a0001", START + 5, "Thanks u/someone, the author was right."),
            "media": {"oembed": {"author_name": "A channel", "title": "Clip"}},
            "crosspost_parent_list": [{"id": "1vo0000", "author": "someone", "title": "Original"}],
            "_meta": {"retrieved_2nd_on": START + 129600, "original_author_deleted": True}}
    fake_archive(monkeypatch, lambda request: httpx.Response(200, json={"data": [item]}))
    acquire_module.acquire_selection(tmp_path, selection(), "comment")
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
    assert [item.payload["id"] for item in read(tmp_path, "comment")[0]] == ["p3a0001"]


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
    found, run = read(tmp_path, "submission")
    assert not found and [gap.reason for gap in run.gaps] == [reason]
