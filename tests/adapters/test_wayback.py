"""The shared Wayback module: listing, picking, capturing and reading copies, and its pace.

The Archive is an ``httpx.MockTransport``; the clock and the pace file are the ``archive_clock``
fixture's (``conftest.py``), so nothing waits for real. Listing rows and the redirect are the
Archive's real ones for a Rotten Tomatoes page and EIA's gasoline workbook.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
from datetime import UTC, datetime
from functools import partial
from itertools import accumulate
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from worldreset.adapters import wayback
from worldreset.adapters.capture import load_capture
from worldreset.adapters.wayback import (
    CDX,
    LISTING_FIELDS,
    PAUSE_SECONDS,
    RETRY_WAITS,
    capture_copy,
    capture_listing,
    copy_time,
    copy_url,
    first_of_each_content,
    last_of_each_day,
    list_captures,
    origin_last_modified,
    politely,
    read_copy,
    read_listing,
)

if TYPE_CHECKING:
    from conftest import ArchiveClock

PAGE = "https://www.rottentomatoes.com/m/oppenheimer_2023"
BARE = "https://rottentomatoes.com/m/oppenheimer_2023"      # its 301 captures are of this URL
GASOLINE = "https://www.eia.gov/petroleum/gasdiesel/xls/pswrgvwall.xls"
SPF_2019Q1 = ("https://www.philadelphiafed.org/-/media/research-and-data/real-time-center/"
              "survey-of-professional-forecasters/2019/spfq119.pdf")


def _archive(monkeypatch: pytest.MonkeyPatch, clock: ArchiveClock,
             answers: dict[str, list[Any]]) -> list[tuple[float, httpx.Request]]:
    """Answer each URL (any CDX query under ``CDX``) with its answers in turn: a status code (a
    copy with a small body), a response, or an exception to raise (a refused connection).
    Returns the requests sent, each with the clock's time."""
    sent: list[tuple[float, httpx.Request]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append((clock.now, request))
        url = str(request.url)
        outcome = answers[CDX if url.startswith(CDX) else url].pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return _copy(b"<html>copy</html>", status=outcome) if isinstance(outcome, int) else outcome

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **options: client(transport=httpx.MockTransport(answer), **options))
    monkeypatch.setattr(httpx, "get", lambda url, **options: httpx.Client().get(url, **options))
    return sent


def _copy(body: bytes, *, status: int = 200, **headers: str) -> httpx.Response:
    """A response streamed as the network sends one: httpx reads a response built from bytes at
    once, and ``iter_raw`` then refuses it."""
    return httpx.Response(status, content=iter([body]), headers={key.replace("_", "-"): value
                                                                 for key, value in headers.items()})


def _digest(body: bytes) -> str:
    return base64.b32encode(hashlib.sha1(body).digest()).decode()


def test_a_gzip_stored_copy_is_kept_as_sent_and_read_back_decoded(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock) -> None:
    # The Archive sends a gzip-stored capture gzip-encoded even when asked for identity; the CDX
    # digest is of those bytes, so decoding them before saving (httpx's iter_bytes) loses it.
    page = b"<html><title>Oppenheimer</title>Tomatometer 93%</html>"
    wire = gzip.compress(page)
    stamp = "20251107090918"
    sent = _archive(monkeypatch, archive_clock, {copy_url(stamp, PAGE): [_copy(
        wire, content_encoding="gzip", content_type="text/html; charset=utf-8",
        x_archive_orig_last_modified="Fri, 07 Nov 2025 09:01:12 GMT",
        x_nid="a-campus-network", x_as="64500", set_cookie="wb-p-SERVER=wwwb-app1; path=/")]})
    copy = capture_copy(tmp_path, PAGE, stamp, "page.html", digest=_digest(wire))
    assert copy is not None and copy.locator == f"wayback/{stamp}/page.html"
    assert copy.path.read_bytes() == wire and sent[0][1].headers["accept-encoding"] == "identity"
    load = partial(load_capture, tmp_path)
    assert read_copy(load, copy.locator) == page
    assert origin_last_modified(load, copy.locator) == datetime(2025, 11, 7, 9, 1, 12, tzinfo=UTC)
    # The saved headers describe the capture only. The Archive also names the network a request
    # came from (x-nid, x-as) and sets a cookie: saved, they would go into a sample.
    assert set(json.loads(load(f"{copy.locator}.headers.json").path.read_text())) == {
        "content-encoding", "content-type", "x-archive-orig-last-modified"}
    # A copy already saved is reused unfetched.
    assert capture_copy(tmp_path, PAGE, stamp, "page.html", digest=_digest(wire)) == copy and len(sent) == 1


def test_a_copy_labelled_gzip_whose_bytes_are_plain_is_read_as_sent(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock) -> None:
    # The backfill's case (kworb and TSA pages): the Archive sent "Content-Encoding: gzip" over a
    # body it had stored decoded. Decoding by the label stopped the whole run.
    page = b"<!DOCTYPE html><html><title>Spotify Daily Chart</title></html>"
    stamp = "20230105101010"
    _archive(monkeypatch, archive_clock, {copy_url(stamp, PAGE): [_copy(
        page, content_encoding="gzip", content_type="text/html; charset=utf-8")]})
    copy = capture_copy(tmp_path, PAGE, stamp, "page.html", digest=_digest(page),
                        complete=lambda body: body.endswith(b"</html>"))
    assert copy is not None and copy.path.read_bytes() == page
    assert read_copy(partial(load_capture, tmp_path), copy.locator) == page


def test_a_copy_sent_in_an_encoding_it_cannot_read_is_skipped_not_saved(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock) -> None:
    # The backfill's case: one kworb copy of 2022-2026 came brotli-encoded, which nothing here
    # decodes. Raising stopped the whole run; saved, the copy would stop every later read.
    body = bytes.fromhex("816a0e0b46a466f50068840e9ff39e52")
    stamp = "20230105101010"
    _archive(monkeypatch, archive_clock, {copy_url(stamp, PAGE): [_copy(body, content_encoding="br")]})
    assert capture_copy(tmp_path, PAGE, stamp, "page.html", digest=_digest(body)) is None
    assert not (tmp_path / "wayback").exists()


def test_a_redirected_request_is_saved_under_the_capture_served(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock) -> None:
    # The real case: the request for 20251105115012 (a 301 capture) is answered with the copy of
    # 20251107090918, 45 hours later. Dated by the request, its Records would open two days early.
    served = copy_url("20251107090918", PAGE)

    def redirect() -> httpx.Response:
        return httpx.Response(302, headers={"location": served,
                                            "x-archive-redirect-reason": "found capture at 20251107090918"})

    _archive(monkeypatch, archive_clock, {copy_url("20251105115012", BARE): [redirect()],
                                          copy_url("20251106000000", PAGE): [redirect()],
                                          served: [200, 200]})
    copy = capture_copy(tmp_path, BARE, "20251105115012", "page.html")
    assert copy is not None and copy.locator == "wayback/20251107090918/page.html"
    assert not (tmp_path / "wayback/20251105115012").exists()
    saved = load_capture(tmp_path, copy.locator)
    assert copy_time(saved.url) == datetime(2025, 11, 7, 9, 9, 18, tzinfo=UTC)
    assert saved.requested_url == copy_url("20251105115012", BARE)
    # A second request the Archive answers with the same capture gets the copy already saved.
    assert capture_copy(tmp_path, PAGE, "20251106000000", "page.html") == copy


def _ends_html(body: bytes) -> bool:
    return body.rstrip().endswith(b"</html>")


WHOLE = b"<html>" + b"row\n" * 400 + b"</html>"
WHOLE_GZIP = gzip.compress(WHOLE)


@pytest.mark.parametrize(("body", "encoding", "check"), [
    # The transfer was cut: the bytes are not the ones the listing's digest names.
    pytest.param(WHOLE[:1024], None, {"digest": _digest(WHOLE)}, id="digest-mismatch"),
    # The crawler cut the body: the digest is of the cut bytes, so only the body tells.
    pytest.param(WHOLE[:1024], None, {"digest": _digest(WHOLE[:1024]), "complete": _ends_html},
                 id="fails-completeness"),
    pytest.param(WHOLE_GZIP[:len(WHOLE_GZIP) // 2], "gzip", {"complete": _ends_html}, id="cut-gzip-body"),
])
def test_a_cut_copy_is_not_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock,
                                 body: bytes, encoding: str | None, check: dict[str, Any]) -> None:
    headers = {"content_encoding": encoding} if encoding else {}
    _archive(monkeypatch, archive_clock, {copy_url("20220528134754", PAGE): [_copy(body, **headers)]})
    assert capture_copy(tmp_path, PAGE, "20220528134754", "page.html", **check) is None
    assert not (tmp_path / "wayback").exists()


def test_a_prefix_listing_is_saved_and_keeps_each_captures_own_url(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock) -> None:
    # SPF's first good capture of the 2019Q1 PDF is under "?la=en" (20190718163125), which an
    # exact listing of the plain URL misses. A prefix listing comes ordered by URL, then time, and
    # the API repeats rows: a row read twice would start a second "run of equal content". Two
    # URLs captured in one second are read in the order of their URLs, the same on every run.
    body = json.dumps([LISTING_FIELDS, ["20200301000000", SPF_2019Q1, "A" * 32, "200", "700000"],
                       ["20190718163125", f"{SPF_2019Q1}?la=en", "B" * 32, "200", "746000"],
                       ["20190718163125", f"{SPF_2019Q1}?la=en", "B" * 32, "200", "746000"],
                       ["20190718163125", SPF_2019Q1, "C" * 32, "301", "500"]])
    sent = _archive(monkeypatch, archive_clock, {CDX: [httpx.Response(200, text=body), httpx.Response(200, text=body)]})
    filename = capture_listing(tmp_path, SPF_2019Q1, "wayback/cdx-spfq119.json", start="20190101",
                               end="20221231", prefix=True)
    listed = read_listing(tmp_path / filename)
    assert [(row.timestamp, row.original) for row in listed] == [
        ("20190718163125", SPF_2019Q1), ("20190718163125", f"{SPF_2019Q1}?la=en"),
        ("20200301000000", SPF_2019Q1)]
    assert list_captures(SPF_2019Q1, start="20190101", end="20221231", prefix=True) == listed
    asked = sent[0][1].url.params
    assert (asked["matchType"], asked["fl"], asked["from"]) == ("prefix", ",".join(LISTING_FIELDS), "20190101")


# Real listings. The Rotten Tomatoes page: two days with several captures, a revisit, a 301 and
# refused (403) captures. The EIA workbook, in the three fields EIA's listings were saved with:
# runs of equal content with revisits inside them.
PAGE_LISTING = [LISTING_FIELDS,
                ["20250520065753", PAGE, "7YCXHVUXZNA4BJNRC7MKKXCLLN6RXZ2V", "200", "42682"],
                ["20250520205836", PAGE, "YREFTFUOQWQIWXRBCBUAAB44JR32OZUJ", "200", "42583"],
                ["20250520205854", PAGE, "YREFTFUOQWQIWXRBCBUAAB44JR32OZUJ", "-", "1100"],
                ["20251105115012", BARE, "3I42H3S6NNFQ2MSVX7XZKYAYSCX5QBYJ", "301", "472"],
                ["20251107090918", PAGE, "UICJMDOFSQ3H3SETLIDDRZG6FM2FV4UP", "200", "42511"],
                ["20251112014522", PAGE, "COL7FKXBHYFPBQBKXIVJ4S5NANG7SSFD", "200", "42673"],
                ["20251112133046", PAGE, "N6S6HBOS4QKKYH5AUASYWGSJXWCQ7PJM", "200", "42557"],
                ["20251112204233", PAGE, "XWGPRFRPALTIJZMAPXO2HAP7MXBNFO2J", "403", "1130"],
                ["20251112204457", PAGE, "K2SU4HWV5VI57A5DUPZ6FMRXNOTIM5VC", "403", "1125"]]
EIA_LISTING = [["timestamp", "digest", "statuscode"],
               ["20220607092523", "B2TD4YRWAYYJUFOKTQE27RPXHEV6GXOT", "200"],
               ["20220613180401", "B2TD4YRWAYYJUFOKTQE27RPXHEV6GXOT", "-"],
               ["20220614181854", "76JCU2GMMAAYIMZ6XHBP2YDDOR6EMCIG", "200"],
               ["20220616191047", "76JCU2GMMAAYIMZ6XHBP2YDDOR6EMCIG", "200"],
               ["20220621070702", "76JCU2GMMAAYIMZ6XHBP2YDDOR6EMCIG", "-"],
               ["20220630120258", "OBNOIGDCT4UFI6CKD4EMKCG4UUJCSR5N", "200"]]


@pytest.mark.parametrize(("listing", "pick", "picked"), [
    pytest.param(PAGE_LISTING, last_of_each_day, ["20250520205836", "20251107090918", "20251112133046"],
                 id="page-last-of-each-day"),
    pytest.param(PAGE_LISTING, first_of_each_content, ["20250520065753", "20250520205836", "20251107090918",
                                                       "20251112014522", "20251112133046"],
                 id="page-first-of-each-content"),
    pytest.param(EIA_LISTING, first_of_each_content, ["20220607092523", "20220614181854", "20220630120258"],
                 id="eia-listing-first-of-each-content"),
    pytest.param(EIA_LISTING, last_of_each_day, ["20220607092523", "20220614181854", "20220616191047",
                                                 "20220630120258"], id="eia-listing-last-of-each-day"),
])
def test_the_selections_pick_successful_captures_from_a_saved_listing(
        tmp_path: Path, listing: list[list[str]], pick: Any, picked: list[str]) -> None:
    (tmp_path / "cdx.json").write_text(json.dumps(listing))
    assert [row.timestamp for row in pick(read_listing(tmp_path / "cdx.json"))] == picked


REFUSED = httpx.ConnectError("[Errno 61] Connection refused")


@pytest.mark.parametrize(("answers", "outcome"), [
    pytest.param([429, 200], "saved", id="429-then-200"),
    pytest.param([REFUSED, 200], "saved", id="refused-then-200"),
    pytest.param([404], None, id="404-no-longer-served"),
    pytest.param([503] * (len(RETRY_WAITS) + 1), "raises", id="503-after-every-wait"),
])
def test_a_refused_request_is_retried_after_growing_waits(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock,
        answers: list[Any], outcome: str | None) -> None:
    sent = _archive(monkeypatch, archive_clock, {copy_url("20251107090918", PAGE): list(answers)})
    if outcome == "raises":
        with pytest.raises(httpx.HTTPStatusError):
            capture_copy(tmp_path, PAGE, "20251107090918", "page.html")
    else:
        copy = capture_copy(tmp_path, PAGE, "20251107090918", "page.html")
        assert (copy is not None) == (outcome == "saved")
    # Each retry follows the next wait in RETRY_WAITS (the pause is shorter than any of them).
    first = sent[0][0]
    assert [when - first for when, _ in sent] == list(accumulate((0.0, *RETRY_WAITS)))[:len(answers)]


def test_a_request_waits_out_the_pause_after_any_process_on_the_machine(archive_clock: ArchiveClock) -> None:
    # The pause is the machine's: another process that sent a request a second ago left its time
    # in the pace file, so this one waits the rest of the pause, and the next one a whole pause.
    other = archive_clock.now - 1.0
    wayback.PACE_FILE.write_text(str(other))
    started: list[float] = []
    for _ in range(2):
        politely(lambda: started.append(archive_clock.now))
    assert started == [other + PAUSE_SECONDS, other + 2 * PAUSE_SECONDS]
