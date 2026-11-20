"""Spotify daily charts: the real sample (Kaggle's rows for 2021-12-18..21 and kworb's US copy of
2021-12-19 23:53:15), Kaggle's zip as acquire.py keeps it, and kworb copies the Archive serves."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import shutil
import zipfile
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.spotify_charts_daily.acquire import acquire, capture_kaggle, keep_kaggle
from worldreset.adapters.spotify_charts_daily.adapter import (
    KAGGLE_HEADER,
    KAGGLE_MANIFEST,
    KAGGLE_TAG,
    KAGGLE_URL,
    KWORB_TAG,
    SpotifyChartsDailyAdapter,
    kworb_url,
    parse_kworb,
    parse_window,
    read_kaggle,
)
from worldreset.adapters.wayback import CDX, LISTING_FIELDS, copy_url
from worldreset.core.models import AdapterRun, Record

if TYPE_CHECKING:
    from conftest import ArchiveClock

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "spotify-charts-daily"
KWORB_US = "wayback/20211219235315/kworb-us.html"
NOW = datetime(2026, 11, 13, tzinfo=UTC)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample (samples/spotify-charts-daily); its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the real sample: Kaggle's rows and kworb's."""
    return list(SpotifyChartsDailyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return SpotifyChartsDailyAdapter(raw_root, selection).run(run_id="test")


def _by_key(run: AdapterRun) -> dict[str, Record]:
    return {record.logical_key: record for record in run.records}


def _zip(rows: list[list[str]]) -> bytes:
    """Kaggle's zip with these rows of charts.csv."""
    text = io.StringIO()
    csv.writer(text, lineterminator="\n").writerows([KAGGLE_HEADER, *rows])
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("charts.csv", text.getvalue())
    return body.getvalue()


def _md5(body: bytes) -> str:
    return base64.b64encode(hashlib.md5(body, usedforsecurity=False).digest()).decode()


def _save_copy(raw_root: Path, served: str, body: bytes, *, requested: str | None = None) -> str:
    """A kworb copy saved as capture_copy saves one: under the capture the Archive served."""
    url = copy_url(served, kworb_url("us"))
    name = f"wayback/{served}/kworb-us.html"
    record_capture(raw_root, name, requested or url, body, captured_at=NOW, content_type="text/html",
                   final_url=url)
    record_capture(raw_root, f"{name}.headers.json", requested or url, b'{"content-type": "text/html"}\n',
                   captured_at=NOW, content_type="application/json", final_url=url)
    return name


def test_a_kaggle_chart_opens_at_the_end_of_the_utc_day_after_its_date(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    found = _by_key(run)
    # Kaggle names regions "Global" and "United States"; Records name them by code.
    first = found["2021-12-20|global|top200|1"]
    assert first.payload == {
        "date": "2021-12-20", "region": "global", "chart": "top200", "rank": 1,
        "track": "All I Want for Christmas Is You", "artist": "Mariah Carey", "streams": 4845717,
        "track_id": "0bYg9bo50gSsH3LtXe2SQn", "trend": "SAME_POSITION"}
    assert first.license_tag == KAGGLE_TAG and first.vintage_key == "1"
    # The boundary: chart 2021-12-20 is hidden through 2021-12-21 23:59:59.999998 UTC and visible
    # from the next microsecond; so is every Kaggle row of the sample a kworb copy does not date
    # earlier, a day later than its date.
    assert first.available_at == datetime(2021, 12, 21, 23, 59, 59, 999999, tzinfo=UTC)
    kaggle = [record for record in run.records if record.availability.precision == "day"]
    assert len(kaggle) == 1600
    assert all(record.available_at == datetime.combine(
        date.fromisoformat(record.payload["date"]) + timedelta(days=1), time(23, 59, 59, 999999), UTC)
        for record in kaggle)
    viral = found["2021-12-21|us|viral50|50"]
    assert viral.payload["streams"] is None and viral.payload["region"] == "us"


def test_a_kworb_copy_taken_before_kaggle_opens_dates_kaggles_rows(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    found = _by_key(run)
    # The copy of 2021-12-19 23:53:15 shows the US chart of 2021-12-18 (the same rank and streams
    # on all 200 rows), 6 minutes 45 seconds before Kaggle's rule would open it. It dates the
    # chart; the values stay Spotify's from Kaggle. kworb's own track ids (21 of the 200 differ:
    # #7 is 65Q2mv3UlVi9eO70OpsmSe on kworb) and lead-only artists are not served.
    us = [found[f"2021-12-18|us|top200|{rank}"] for rank in range(1, 201)]
    assert {record.available_at for record in us} == {datetime(2021, 12, 19, 23, 53, 15, tzinfo=UTC)}
    assert {record.license_tag for record in us} == {KAGGLE_TAG}
    assert us[0].availability.reference.startswith(copy_url("20211219235315", kworb_url("us")))
    window = parse_window({"start_day": "2021-12-18", "end_day": "2021-12-18", "regions": ["us"],
                           "charts": ["top200"]})
    kaggle = {row["rank"]: row for row in read_kaggle(tmp_path / "kaggle/charts.zip", window)}
    assert {record.payload["rank"]: record.payload for record in us} == kaggle
    assert us[6].payload["track_id"] == "77khP2fIVhSW23NwxrRluh"
    assert us[4].payload["artist"] == "Bing Crosby, Ken Darby Singers, John Scott Trotter & His Orchestra"


def test_where_kaggle_has_no_row_a_kworb_copy_gives_kworbs_own_row(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    del selection["kaggle"]
    found = _by_key(_run(tmp_path, selection))
    seventh = found["2021-12-18|us|top200|7"]
    assert (seventh.license_tag, seventh.available_at) == (KWORB_TAG, datetime(2021, 12, 19, 23, 53, 15, tzinfo=UTC))
    assert seventh.provenance["url"] == copy_url("20211219235315", kworb_url("us"))
    assert seventh.payload == {
        "date": "2021-12-18", "region": "us", "chart": "top200", "rank": 7,
        "track": "A Holly Jolly Christmas - Single Version", "artist": "Burl Ives", "streams": 1103539,
        "track_id": "65Q2mv3UlVi9eO70OpsmSe", "trend": "MOVE_UP"}


KWORB_HEAD = """<span class="pagetitle">Spotify Daily Chart - {title} | <a href="global_daily_totals.html">Totals</a></span>
<table class="sortable" id="spotifydaily">
<thead><tr><th class="np">Pos</th><th class="np">P+</th><th class="mp text col-title">Artist and Title</th><th>Days</th><th>Pk</th><th class="mini text">(x?)</th><th>Streams</th><th>Streams+</th><th>7Day</th><th>7Day+</th><th>Total</th></tr></thead>
<tbody>
{row}
</tbody></table>
"""


@pytest.mark.parametrize(("title", "row", "expected"), [
    # Global, copied 2026-08-01 09:18:19: from some later year kworb links featured artists after
    # the title, all of which are kept.
    pytest.param("Global - 2026/07/30", """<tr><td class="np">1</td>
<td class="np">=</td>
<td class="text mp"><div><a href="../artist/0EmeFodog0BfCgMzAIvKQp.html">Shakira</a> - <a href="../track/0kosUz0jePvjiz4ctmR6wL.html">Dai Dai</a> (w/ <a href="../artist/3wcj11K77LjEY1PkEazffa.html">Burna Boy</a>)</div></td>
<td>71</td>
<td>1</td><td class="np mini text">(x25)</td>
<td>5,305,435</td>
<td>-45,981</td>
<td class="smaller">39,385,930</td>
<td class="smaller">-929,032</td>
<td>264,468,855</td></tr>""",
                 {"date": "2026-07-30", "region": "global", "rank": 1, "track": "Dai Dai",
                  "artist": "Shakira, Burna Boy", "streams": 5305435, "track_id": "0kosUz0jePvjiz4ctmR6wL",
                  "trend": "SAME_POSITION"}, id="featured-artists"),
    # United States, copied 2026-09-02 23:38:19: kworb does not escape a "<" in a title; the copy
    # was a Gap before link texts were read to their closing tag.
    pytest.param("United States - 2026/09/01", """<tr><td class="np">155</td>
<td class="np">-13</td>
<td class="text mp"><div><a href="../artist/1McMsnEElThX1knmY4oliG.html">Olivia Rodrigo</a> - <a href="../track/6Hdc3IQeyCxG5d14uAcwQW.html">u + me = <3</a></div></td>
<td>78</td>
<td>5</td><td class="np mini text"></td>
<td>319,806</td>
<td>-8,028</td>
<td class="smaller">1,244,258</td>
<td class="smaller">-7,115</td>
<td>43,071,540</td></tr>""",
                 {"date": "2026-09-01", "region": "us", "rank": 155, "track": "u + me = <3",
                  "artist": "Olivia Rodrigo", "streams": 319806, "track_id": "6Hdc3IQeyCxG5d14uAcwQW",
                  "trend": "MOVE_DOWN"}, id="unescaped-title"),
])
def test_a_kworb_row_reads_as_printed(title: str, row: str, expected: dict[str, Any]) -> None:
    page = parse_kworb(KWORB_HEAD.format(title=title, row=row).encode())
    assert page.rows == [{**expected, "chart": "top200"}]


def test_every_selected_chart_day_and_rank_without_a_row_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    run = _run(tmp_path, selection)
    # Kaggle's global Top 200 ends on 2021-12-20, and kworb has no global copy those days.
    assert [(gap.reason, gap.time_range) for gap in run.gaps] == [
        ("chart_not_captured:2021-12-21|global|top200", ("2021-12-21", "2021-12-21"))]
    # Kaggle lacks a few ranks (2017-07-20 global Top 200 has no #5, #13, #30, #39): each is a Gap.
    member = zipfile.ZipFile(tmp_path / "kaggle/charts.zip").read("charts.csv").decode()
    rows = [row for row in list(csv.reader(io.StringIO(member)))[1:]
            if not (row[2] == "2021-12-20" and row[5] == "Global" and row[6] == "top200" and row[1] in ("5", "13"))]
    other = tmp_path / "missing-ranks"
    (other / "kaggle").mkdir(parents=True)
    (other / "download.zip").write_bytes(_zip(rows))
    keep_kaggle(other, other / "download.zip", {"x-goog-hash": f"md5={_md5(_zip(rows))}"}, NOW, None)
    run = _run(other, {**selection, "listings": [], "copies": []})
    assert sorted(gap.reason for gap in run.gaps if gap.reason.startswith("rank_missing")) == [
        "rank_missing:2021-12-20|global|top200|13", "rank_missing:2021-12-20|global|top200|5"]


@pytest.mark.parametrize(("change", "message"), [
    # Kaggle's early-2017 UK charts are a later recount: a region must be checked first.
    pytest.param({"regions": ["global", "gb"]}, r"regions \['gb'\] are not served", id="unchecked-region"),
    pytest.param({"regions": ["Global"]}, r"regions \['Global'\] are not served", id="region-by-name"),
    pytest.param({"end_day": "2022-01-05"}, "no route serves viral50 after 2021-12-31", id="viral50-after-2021"),
    pytest.param({"charts": ["top100"]}, r"charts \['top100'\]", id="unknown-chart"),
    pytest.param({"start_day": "2021-12-22"}, "after end_day", id="reversed-window"),
])
def test_a_selection_outside_what_was_checked_is_refused(tmp_path: Path, change: dict[str, Any],
                                                         message: str) -> None:
    selection = {**write_sample(tmp_path), **change}
    with pytest.raises(ValueError, match=message):
        _run(tmp_path, selection)
    with pytest.raises(ValueError, match=message):                  # before any download
        acquire(tmp_path / "other", selection)


def test_a_selection_without_its_window_is_refused(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    del selection["regions"]
    with pytest.raises(KeyError, match="regions"):
        _run(tmp_path, selection)


def test_a_copy_is_dated_by_the_capture_served_and_a_later_copy_adds_nothing(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    page = (tmp_path / KWORB_US).read_bytes()
    # Asked for 2021-12-19 15:00:00, the Archive sent the copy of 23:10:00. Dated by the request,
    # the chart would open eight hours early.
    redirected = _save_copy(tmp_path, "20211219231000", page, requested=copy_url("20211219150000", kworb_url("us")))
    later = _save_copy(tmp_path, "20211219235000", page)
    first = _by_key(_run(tmp_path, {**selection, "copies": [later, redirected]}))["2021-12-18|us|top200|1"]
    assert first.available_at == datetime(2021, 12, 19, 23, 10, tzinfo=UTC)
    # A copy taken after Kaggle's rule opens the chart leaves Kaggle's row and time in place.
    after = _save_copy(tmp_path, "20211220031000", page)
    first = _by_key(_run(tmp_path, {**selection, "copies": [after]}))["2021-12-18|us|top200|1"]
    assert first.available_at == datetime(2021, 12, 19, 23, 59, 59, 999999, tzinfo=UTC)


def test_a_row_a_kworb_copy_prints_otherwise_is_a_revision_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    # A copy of the time printing other streams for #1 shows Kaggle holds a later version of that
    # row (the UK-2017 recount kind): no Record and no rank_missing, one revised_after_print Gap.
    # The other 199 rows agree and open at the copy.
    page = (tmp_path / KWORB_US).read_bytes().replace(b"1,639,266", b"1,639,267")
    differing = _save_copy(tmp_path, "20211219231000", page)
    run = _run(tmp_path, {**selection, "copies": [differing]})
    found = _by_key(run)
    assert "2021-12-18|us|top200|1" not in found
    assert found["2021-12-18|us|top200|2"].available_at == datetime(2021, 12, 19, 23, 10, tzinfo=UTC)
    assert [(gap.locator, gap.reason, gap.time_range) for gap in run.gaps] == [
        (differing, "revised_after_print:2021-12-18|us|top200|1", ("2021-12-18", "2021-12-18")),
        (None, "chart_not_captured:2021-12-21|global|top200", ("2021-12-21", "2021-12-21"))]


def test_an_unreadable_copy_is_a_gap_and_changed_bytes_raise(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    # The Archive's own error page saved as a copy: not kworb's chart page.
    error = _save_copy(tmp_path, "20211220000000", b"<html><body>Wayback Machine error</body></html>")
    run = _run(tmp_path, {**selection, "copies": [error, "wayback/20211221000000/kworb-us.html"]})
    assert {(gap.locator, gap.reason) for gap in run.gaps} >= {
        (error, "copy_unreadable:no chart title or table"),
        ("wayback/20211221000000/kworb-us.html", "capture_missing")}
    # A copy whose bytes changed after capture is not a Gap: the run stops.
    (tmp_path / KWORB_US).write_bytes((SAMPLE / KWORB_US).read_bytes().replace(b"Brenda Lee", b"Brenda Lea"))
    with pytest.raises(ValueError, match="capture bytes changed"):
        _run(tmp_path, selection)


def test_acquire_keeps_kaggles_zip_and_a_rerun_downloads_nothing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock) -> None:
    # The served zip holds rows outside the selection (another region, a later day).
    rows = [["Shape of You", "1", "2021-12-18", "Ed Sheeran", "https://open.spotify.com/track/7qiZfU4dY1lWllzX7mPBI3",
             "United Kingdom", "top200", "SAME_POSITION", "100"],
            ["abcdefu", "1", "2021-12-18", "GAYLE", "https://open.spotify.com/track/4fouWK6XVHhzl78KzQ1UjL",
             "Global", "top200", "SAME_POSITION", "200"],
            ["abcdefu", "1", "2021-12-22", "GAYLE", "https://open.spotify.com/track/4fouWK6XVHhzl78KzQ1UjL",
             "Global", "top200", "SAME_POSITION", "300"]]
    served = _zip(rows)
    storage = "https://storage.googleapis.com/kaggle-data-sets/1265407/3163089/bundle/archive.zip"
    sent: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        if str(request.url) == KAGGLE_URL:
            return httpx.Response(302, headers={"location": storage})
        if str(request.url) == storage:
            return httpx.Response(200, content=iter([served]), headers={
                "x-goog-hash": f"crc32c=AAAAAA==, md5={_md5(served)}", "content-type": "application/zip",
                "last-modified": "Wed, 09 Feb 2022 20:00:33 GMT"})
        assert str(request.url).startswith(CDX), request.url
        return httpx.Response(200, text=json.dumps([LISTING_FIELDS]))

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **options: client(transport=httpx.MockTransport(answer), **options))
    whole = {"start_day": "2021-12-18", "end_day": "2021-12-21", "regions": ["global"], "charts": ["top200"]}
    chosen = acquire(tmp_path / "whole", whole)
    assert (chosen["kaggle"], chosen["copies"], chosen["unserved"]) == (KAGGLE_MANIFEST, [], [])
    manifest = json.loads(load_capture(tmp_path / "whole", KAGGLE_MANIFEST).path.read_text())
    assert (tmp_path / "whole/kaggle/charts.zip").read_bytes() == served
    assert manifest["url"] == KAGGLE_URL
    assert manifest["kaggle_response"]["last-modified"] == "Wed, 09 Feb 2022 20:00:33 GMT"
    # A rerun, here over another window of the whole zip, reuses it, and nothing is doubled.
    acquire(tmp_path / "whole", {**whole, "start_day": "2021-12-19"})
    assert sent.count(storage) == 1
    assert [record.payload["streams"] for record in _run(tmp_path / "whole", chosen).records] == [200]
    # A cut keeps only the selection's rows; a rerun with another cut is refused, not mixed in.
    capture_kaggle(tmp_path / "cut", parse_window(whole))
    assert zipfile.ZipFile(tmp_path / "cut/kaggle/charts.zip").read("charts.csv").decode().splitlines() == [
        ",".join(KAGGLE_HEADER), ",".join(rows[1])]
    with pytest.raises(FileExistsError, match="#filtered=regions=global;charts=top200;days=2021-12-18..2021-12-21"):
        capture_kaggle(tmp_path / "cut", parse_window({**whole, "regions": ["us"]}))
    assert sent.count(storage) == 2
