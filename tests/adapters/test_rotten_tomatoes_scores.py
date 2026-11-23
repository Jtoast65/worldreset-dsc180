"""Rotten Tomatoes scores: the real sample (samples/rotten-tomatoes-scores: film pages in each score
block layout, 2017-2025, each cut to the parts about the film), more real pages cut the same way
(rotten_tomatoes_pages/), the selection rules, and acquire's picks against a stand-in Archive.

The expected values below were read off the whole Wayback copies, field by field, against a
second reading of each page (README.md, "Page layouts").
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.rotten_tomatoes_scores.acquire import acquire
from worldreset.adapters.rotten_tomatoes_scores.adapter import (
    RottenTomatoesScoresAdapter,
    parse_films,
)
from worldreset.adapters.rotten_tomatoes_scores.film_page import (
    AudienceNotInCopy,
    UnreadablePage,
    read_page,
)
from worldreset.adapters.wayback import CDX, LISTING_FIELDS, copy_time, copy_url
from worldreset.core.models import AdapterRun, Record, reason_code

if TYPE_CHECKING:
    from conftest import ArchiveClock

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "rotten-tomatoes-scores"
# Real pages cut as the sample's are (canonical link, JSON-LD without its review list, score block
# and its score data), named <slug>-<capture>.html.
PAGES = Path(__file__).resolve().parent / "rotten_tomatoes_pages"
OPPENHEIMER = "https://www.rottentomatoes.com/m/oppenheimer_2023"
ENDGAME = "https://www.rottentomatoes.com/m/avengers_endgame"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample; its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((raw_root / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return RottenTomatoesScoresAdapter(raw_root, selection).run(run_id="test")


def _by_id(run: AdapterRun) -> dict[str, Record]:
    return {record.record_id: record for record in run.records}


def sample_records(tmp_path: Path) -> list[Record]:
    return list(_run(tmp_path, write_sample(tmp_path)).records)


def save_copy(raw_root: Path, name: str, url: str, body: bytes, *, memento: datetime | None = None) -> str:
    """Save ``body`` as the copy ``name`` of the capture at ``url`` (a ``copy_url``), with the
    headers ``capture_copy`` saves: the Archive's Memento-Datetime, that of the capture unless
    ``memento`` says otherwise. Returns ``name``."""
    stamp = format_datetime(memento or copy_time(url), usegmt=True)
    for filename, content in ((name, body), (f"{name}.headers.json", json.dumps({"memento-datetime": stamp}).encode())):
        record_capture(raw_root, filename, url, content, captured_at=datetime(2026, 11, 20, tzinfo=UTC))
    return name


# What each sample page shows: tomatometer, review_count, certified, audience_score,
# audience_count, audience_verified, audience_certified.
SHOWN = [
    # The 2017 panel. The PR's reader took the audience meter (45) for the Tomatometer and set
    # certified from the header's "Certified Fresh" links on every page.
    pytest.param("m/the_mummy_2017", "2017-06-10T15:30:39Z", "The Mummy",
                 (17, 185, False, 45, None, False, None), id="2017-panel-not-certified"),
    # The panel's late-2018 arrangement (consensus between critics and audience).
    pytest.param("m/dunkirk_2017", "2018-11-04T01:59:06Z", "Dunkirk",
                 (92, 401, True, 81, None, False, None), id="2018-panel-rearranged"),
    # mop-ratings-wrap with a verified audience score; 2,868 verified ratings, 2,191 liked.
    pytest.param("m/tenet", "2020-09-15T15:49:20Z", "Tenet",
                 (73, 248, False, 76, 2868, True, None), id="2020-mop-verified"),
    # score-board the evening before release: no audience score yet.
    pytest.param("m/oppenheimer_2023", "2023-07-20T23:45:29Z", "Oppenheimer",
                 (93, 202, True, None, None, None, None), id="2023-board-before-release"),
    pytest.param("m/oppenheimer_2023", "2023-07-21T20:09:32Z", "Oppenheimer",
                 (94, 258, True, 94, 905, True, None), id="2023-board-release-day"),
    # media-scorecard whose JSON-LD rates the audience score (81 of 5,480 audience reviews), not
    # the Tomatometer (92 of 473); the audience score of all users is 27,619 liked of 34,122.
    pytest.param("m/dunkirk_2017", "2024-05-01T03:40:17Z", "Dunkirk",
                 (92, 473, True, 81, 34122, False, None), id="2024-scorecard-json-ld-audience"),
    # The page also carries The Batman's "audienceScore":87 in its franchise list (kept in the
    # cut): the PR's reader stored 87 and no Tomatometer.
    pytest.param("m/oppenheimer_2023", "2024-06-03T05:54:31Z", "Oppenheimer (2023)",
                 (93, 506, True, 91, 14732, True, None), id="2024-scorecard-franchise-list"),
    # Popcornmeter with its certified badge; the copy came gzip-encoded on the wire.
    pytest.param("m/oppenheimer_2023", "2025-11-07T09:09:18Z", "Oppenheimer (2023)",
                 (93, 513, True, 91, 15567, True, True), id="2025-popcornmeter-gzip"),
]


@pytest.mark.parametrize(("path", "since", "title", "shown"), SHOWN)
def test_each_layout_gives_the_films_own_scores(tmp_path: Path, path: str, since: str, title: str,
                                                shown: tuple[Any, ...]) -> None:
    record = _by_id(_run(tmp_path, write_sample(tmp_path)))[f"rotten-tomatoes-scores:{path}:{since}"]
    fields = ("tomatometer", "review_count", "certified", "audience_score", "audience_count",
              "audience_verified", "audience_certified")
    assert tuple(record.payload[field] for field in fields) == shown
    assert (record.payload["path"], record.payload["title"], record.payload["since"]) == (path, title, since)


def test_a_record_opens_at_the_capture_the_archive_served(tmp_path: Path) -> None:
    """available_at is the capture the Archive served: the timestamp of the copy's own URL, which
    the copy's saved Memento-Datetime confirms. The PR took it from a time typed in the selection,
    and a redirect served a later capture under it (finding 1); a selection now holds no time."""
    run = _run(tmp_path, write_sample(tmp_path))
    assert len(run.records) == 10
    for record in run.records:
        locator = record.provenance["raw_locator"]
        memento = json.loads((tmp_path / f"{locator}.headers.json").read_text())["memento-datetime"]
        assert record.available_at == copy_time(record.availability.reference) == parsedate_to_datetime(memento)
        assert record.availability.reference == record.provenance["url"]
    assert _by_id(run)["rotten-tomatoes-scores:m/oppenheimer_2023:2023-07-21T20:09:32Z"].available_at == \
        datetime(2023, 7, 21, 20, 9, 32, tzinfo=UTC)


def test_a_copy_with_the_same_state_adds_no_version(tmp_path: Path) -> None:
    """A copy whose scores equal the film's previous copy's is not a new version; one whose
    counts moved is. The sample's 2023-07-23 page, saved again as a later capture (a synthetic
    capture time, the real bytes), adds nothing."""
    selection = write_sample(tmp_path)
    source = (tmp_path / "cut/20230723202441/oppenheimer_2023.html").read_bytes()
    film = selection["films"][3]
    film["days"][0][1] = "2023-07-24"
    film["copies"].insert(4, save_copy(tmp_path, "cut/20230724000000/oppenheimer_2023.html",
                                       copy_url("20230724000000", OPPENHEIMER), source))
    run = _run(tmp_path, selection)
    since = sorted(record.payload["since"] for record in run.records if record.logical_key == "m/oppenheimer_2023")
    assert since[:4] == ["2023-07-20T23:45:29Z", "2023-07-21T20:09:32Z", "2023-07-22T23:58:17Z",
                         "2023-07-23T20:24:41Z"]
    assert "2023-07-24T00:00:00Z" not in since
    assert not run.gaps


def test_unreadable_unserved_and_empty_windows_are_gaps(tmp_path: Path) -> None:
    """Fail closed: a copy no reader can read, a capture the Archive would not serve and a
    window with no readable copy are Gaps, each on its day (the PR counted unreadable pages and
    gave no Gap). Two copies are the sample's own bytes saved under Oppenheimer: Tenet's page
    (another film's page at this URL) and the 2023-07-23 page cut to its JSON-LD (no score
    block)."""
    selection = write_sample(tmp_path)
    tenet = (tmp_path / "cut/20200915154920/tenet.html").read_bytes()
    oppenheimer = (tmp_path / "cut/20230723202441/oppenheimer_2023.html").read_text()
    no_block = oppenheimer[:oppenheimer.index("<score-board")].encode()
    film = selection["films"][3]
    for stamp, body in (("20230801120000", tenet), ("20230802120000", no_block)):
        film["copies"].append(save_copy(tmp_path, f"cut/{stamp}/oppenheimer_2023.html", copy_url(stamp, OPPENHEIMER), body))
    film["days"] = [*film["days"], ["2023-08-01", "2023-08-02"], ["2023-09-01", "2023-09-03"]]
    film["days"].sort()
    film["unserved"] = [copy_url("20230803101010", OPPENHEIMER)]
    run = _run(tmp_path, selection)
    gaps = sorted((reason_code(gap.reason), gap.time_range, gap.reason) for gap in run.gaps)
    assert [(code, time_range) for code, time_range, _ in gaps] == [
        ("copy_not_served", ("2023-08-03", "2023-08-03")),
        ("copy_unreadable", ("2023-08-01", "2023-08-01")),
        ("copy_unreadable", ("2023-08-02", "2023-08-02")),
        ("no_readable_capture", ("2023-08-01", "2023-08-02")),
        ("no_readable_capture", ("2023-09-01", "2023-09-03")),
    ]
    assert "the page is /m/tenet, not /m/oppenheimer_2023" in gaps[1][2]
    assert "score blocks of 0 layouts" in gaps[2][2]
    assert not [record for record in run.records if "2023-08" in record.payload["since"]]


def test_a_copy_whose_memento_datetime_names_another_time_is_a_gap(tmp_path: Path) -> None:
    """The time a Record opens at is the copy URL's, and the Archive's Memento-Datetime saved with
    the copy must name the same capture. Where they differ (here the header is changed to the
    next day's capture), the copy's time is not proven: a Gap on its day, no Record."""
    selection = write_sample(tmp_path)
    film = selection["films"][3]
    assert film["copies"][1] == "cut/20230721200932/oppenheimer_2023.html"
    name = save_copy(tmp_path, "wayback/20230721200932/oppenheimer_2023.html", copy_url("20230721200932", OPPENHEIMER),
                     (tmp_path / film["copies"][1]).read_bytes(), memento=datetime(2023, 7, 22, 23, 58, 17, tzinfo=UTC))
    film["copies"][1] = name
    run = _run(tmp_path, selection)
    assert [(gap.locator, gap.reason, gap.time_range) for gap in run.gaps] == [
        (name, "copy_time_unconfirmed:Sat, 22 Jul 2023 23:58:17 GMT", ("2023-07-21", "2023-07-21"))]
    assert "rotten-tomatoes-scores:m/oppenheimer_2023:2023-07-21T20:09:32Z" not in _by_id(run)


@pytest.mark.parametrize(("page", "path", "shown"), [
    # The count beside the score reads "2,500+ Ratings"; the link reads type=verified_audience,
    # and the page's verified score is 74, of 2,252 liked and 798 not (its score of all users is
    # 43). The reader that took the kind from the label called the page unreadable.
    pytest.param("wonder_woman_1984-20210208190902.html", "m/wonder_woman_1984", (74, 3050, True),
                 id="2021-label-names-no-kind-link-verified"),
    # The same label, "50,000+ Ratings", with type=user: the score of all users (the page has no
    # verified score).
    pytest.param("avengers_endgame-20210209232006.html", "m/avengers_endgame", (90, 59264, False),
                 id="2021-label-names-no-kind-link-user"),
])
def test_the_score_boards_audience_kind_is_its_links(page: str, path: str, shown: tuple[Any, ...]) -> None:
    """In early 2021 the score-board's banded count names no kind; the link under the score does,
    and the audience count is that kind's base."""
    scores = read_page((PAGES / page).read_bytes(), path)
    assert (scores.audience_score, scores.audience_count, scores.audience_verified) == shown


def test_a_score_board_label_that_contradicts_its_link_is_unreadable() -> None:
    """A label that names the verified kind beside a link to all users' reviews: the page does not
    say which kind it shows, so neither is recorded (the Endgame page with its label changed)."""
    page = (PAGES / "avengers_endgame-20210209232006.html").read_text()
    changed = page.replace(">50,000+ Ratings</a>", ">50,000+ Verified Ratings</a>")
    assert changed != page
    with pytest.raises(UnreadablePage, match="audience label '50,000\\+ Verified Ratings', link type=user"):
        read_page(changed.encode(), "m/avengers_endgame")


def test_a_copy_without_the_audience_half_is_a_gap_not_a_null_score(tmp_path: Path) -> None:
    """Avengers: Endgame's copy of 2019-05-26 shows the Tomatometer half only (the page drew the
    audience half in the browser). It is a Gap on its day, and the film keeps its 2019-04-28 state
    with the audience score 92; the reader before read it as a version with no audience score."""
    with pytest.raises(AudienceNotInCopy):
        read_page((PAGES / "avengers_endgame-20190526231519.html").read_bytes(), "m/avengers_endgame")
    listing = [LISTING_FIELDS, ["20190428225008", ENDGAME, "R74YFCQDFXLZ3HX7EPZAZ74F54MXSYBI", "200", "55810"],
               ["20190526231519", ENDGAME, "KGI2WUDDZOQE2I3CR7BSSRZAMIQ62OLH", "200", "57987"]]
    record_capture(tmp_path, "wayback/cdx-avengers_endgame.json", CDX, json.dumps(listing).encode(),
                   captured_at=datetime(2026, 11, 20, tzinfo=UTC))
    copies = [save_copy(tmp_path, f"cut/{stamp}/avengers_endgame.html", copy_url(stamp, ENDGAME),
                        (PAGES / f"avengers_endgame-{stamp}.html").read_bytes())
              for stamp in ("20190428225008", "20190526231519")]
    run = _run(tmp_path, {"films": [{"url": ENDGAME, "days": [["2019-04-28", "2019-05-26"]],
                                     "listing": "wayback/cdx-avengers_endgame.json", "copies": copies,
                                     "unserved": []}]})
    assert [(record.payload["since"], record.payload["tomatometer"], record.payload["audience_score"])
            for record in run.records] == [("2019-04-28T22:50:08Z", 96, 92)]
    assert [(gap.locator, gap.reason, gap.time_range) for gap in run.gaps] == [
        (copies[1], "audience_not_in_copy", ("2019-05-26", "2019-05-26"))]


def test_the_certified_flag_reads_both_spellings_of_its_state() -> None:
    """From late 2020 the Tomatometer icon's class is "certified-fresh", before "certified_fresh";
    reading only the second called Black Panther not Certified Fresh on 2020-11-09, against the
    page's own score info ("certified": true), which the reader now also checks."""
    scores = read_page((PAGES / "black_panther_2018-20201109032406.html").read_bytes(), "m/black_panther_2018")
    assert (scores.tomatometer, scores.review_count, scores.certified) == (97, 515, True)
    assert (scores.audience_score, scores.audience_count, scores.audience_verified) == (79, 20550, False)


def test_a_page_whose_json_ld_and_score_block_disagree_is_unreadable() -> None:
    """Godzilla vs. Kong on its release day: the JSON-LD rates 80% of 194 reviews, the score block
    shows 81% of 187. Neither is taken: the copy is a Gap (in the run, copy_unreadable)."""
    with pytest.raises(UnreadablePage, match=r"JSON-LD Tomatometer \(80, 194\), score block \(81, 187\)"):
        read_page((PAGES / "godzilla_vs_kong-20210331230745.html").read_bytes(), "m/godzilla_vs_kong")


@pytest.mark.parametrize(("films", "problem"), [
    pytest.param([{"url": "https://www.rottentomatoes.com/m/tenet", "days": [["2016-12-31", "2017-01-05"]]}],
                 "outside 2017-01-01..2026-08-31", id="before-the-checked-days"),
    pytest.param([{"url": "https://www.rottentomatoes.com/m/tenet", "days": [["2026-08-01", "2026-09-01"]]}],
                 "outside 2017-01-01..2026-08-31", id="after-the-checked-days"),
    pytest.param([{"url": "https://www.rottentomatoes.com/m/tenet", "days": [["2020-09-01", "2020-09-10"],
                                                                              ["2020-09-10", "2020-09-12"]]}],
                 "disjoint", id="overlapping-windows"),
    pytest.param([{"url": "https://rottentomatoes.com/m/tenet", "days": [["2020-09-01", "2020-09-10"]]}],
                 "not a Rotten Tomatoes film page URL", id="not-the-page-url"),
    pytest.param([{"url": "https://www.rottentomatoes.com/m/tenet", "days": [["2020-09-01", "2020-09-10"]]}] * 2,
                 "named twice", id="film-twice"),
])
def test_a_selection_outside_the_checked_days_or_malformed_is_refused(films: list[dict[str, Any]],
                                                                       problem: str) -> None:
    """The page reader was checked on pages of 2017-01 to 2026-10: a window outside the Source's
    days could meet a layout no reader knows."""
    with pytest.raises(ValueError, match=problem):
        parse_films({"films": films})


# The Archive's real listing rows of Oppenheimer's page, 2025-11-05..12: a 301 of the bare
# domain (which redirects to 20251107090918), two captures on 11-12 and two refused ones. The
# digests of the 200 rows are replaced by the SHA-1 of the stand-in bodies below.
ROWS = [["20251105115012", "https://rottentomatoes.com/m/oppenheimer_2023", "3I42H3S6NNFQ2MSVX7XZKYAYSCX5QBYJ", "301", "472"],
        ["20251107090918", OPPENHEIMER, "<body-a>", "200", "42511"],
        ["20251112014522", OPPENHEIMER, "<body-b>", "200", "42673"],
        ["20251112133046", OPPENHEIMER, "<body-c>", "200", "42557"],
        ["20251112204233", OPPENHEIMER, "XWGPRFRPALTIJZMAPXO2HAP7MXBNFO2J", "403", "1130"]]


def _digest(body: bytes) -> str:
    return base64.b32encode(hashlib.sha1(body).digest()).decode()


def test_acquire_takes_the_last_capture_of_each_day_the_archive_serves_as_listed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock) -> None:
    """Per day of the film's windows, the captures with status 200 are asked for latest first, by
    each row's own URL and digest, until one is served with its listed bytes. On 11-12 the last
    capture is redirected to the day's earlier one (as Wonder Woman 1984's 2021-01-13 21:56 was
    to 19:50): not saved under the asked time, and the earlier capture is then asked for by its
    own digest and kept (the Source before gave the day up). On 11-07 the day's only capture
    replays bytes that never hash to its listed digest (as Avengers: Endgame's ArchiveBot capture
    of 2019-06-24 does): the day is unserved, a Gap. The 301 and 403 rows are never asked for. A
    URL the Archive lists no successful capture of is an error, not an empty Source."""
    bodies = {"<body-a>": b"a" * 50, "<body-b>": b"b" * 50, "<body-c>": b"c" * 50}
    rows = [[*row[:2], _digest(bodies[row[2]]) if row[2] in bodies else row[2], *row[3:]] for row in ROWS]
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        asked.append(url)
        if url.startswith(CDX):
            # The CDX API answers an empty body when it lists nothing.
            listed = request.url.params["url"] == OPPENHEIMER
            return httpx.Response(200, text=json.dumps([LISTING_FIELDS, *rows]) if listed else "")
        if url == copy_url("20251107090918", OPPENHEIMER):     # the stored body, framed otherwise
            return httpx.Response(200, content=iter([b"a" * 49]))
        if url == copy_url("20251112133046", OPPENHEIMER):     # the Archive sends another capture
            return httpx.Response(302, headers={"location": copy_url("20251112014522", OPPENHEIMER)})
        if url == copy_url("20251112014522", OPPENHEIMER):
            return httpx.Response(200, content=iter([bodies["<body-b>"]]),
                                  headers={"memento-datetime": "Wed, 12 Nov 2025 01:45:22 GMT"})
        raise AssertionError(f"unexpected request {url}")

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **options: client(transport=httpx.MockTransport(answer), **options))
    chosen = acquire(tmp_path, {"films": [{"url": OPPENHEIMER, "days": [["2025-11-05", "2025-11-12"]]}]})
    film = chosen["films"][0]
    assert film["copies"] == ["wayback/20251112014522/oppenheimer_2023.html"]
    assert film["unserved"] == [copy_url("20251107090918", OPPENHEIMER)]
    copies = [url for url in asked if not url.startswith(CDX)]
    assert copies == [copy_url("20251107090918", OPPENHEIMER),
                      copy_url("20251112133046", OPPENHEIMER), copy_url("20251112014522", OPPENHEIMER),
                      copy_url("20251112014522", OPPENHEIMER)]
    assert not (tmp_path / "wayback/20251112133046").exists()
    assert (tmp_path / film["listing"]).exists()
    with pytest.raises(ValueError, match="no successful capture of https://www.rottentomatoes.com/m/no_such_film"):
        acquire(tmp_path, {"films": [{"url": "https://www.rottentomatoes.com/m/no_such_film",
                                      "days": [["2025-11-05", "2025-11-12"]]}]})


def test_the_sample_names_no_critic_or_user(tmp_path: Path) -> None:
    """The sample pages are cut to the parts about the film: no critic review (the JSON-LD's
    review list is cut out), no critic or user page link. Names left are the film's credits."""
    for page in SAMPLE.glob("cut/*/*.html"):
        text = page.read_text()
        assert '"review"' not in text and "reviewBody" not in text, page
        # A critic's or user's page; RT's critic self-submission form names nobody.
        assert not re.search(r"/critics?/(?!self-submission/)|/user/", text), page
