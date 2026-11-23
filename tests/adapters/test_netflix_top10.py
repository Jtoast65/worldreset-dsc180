"""Netflix Top 10: the real sample (samples/netflix-top10: Wayback copies of both TSVs from the
launch to 2021-12-14 and of the week views begin, cut to five weeks and, in the countries file, to
Austria and the United States) and copies cut from it."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import shutil
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.netflix_top10.acquire import acquire
from worldreset.adapters.netflix_top10.adapter import (
    LAUNCH_POST,
    ZONE,
    NetflixTop10Adapter,
    copy_problem,
)
from worldreset.adapters.wayback import CDX, copy_url, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

if TYPE_CHECKING:
    from conftest import ArchiveClock

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "netflix-top10"
GLOBAL_TSV = "https://top10.netflix.com/data/all-weeks-global.tsv"
COUNTRIES_TSV = "https://top10.netflix.com/data/all-weeks-countries.tsv"
# The global file's launch copy (2021-11-16 22:24:32), whole and as the Archive sent it
# (gzip-encoded; it hashes to the digest the Archive lists for it), and where acquire saves it.
LAUNCH_GLOBAL_WIRE = (Path(__file__).with_name("netflix-top10-launch-global.tsv.gz")).read_bytes()
LAUNCH_GLOBAL = "wayback/20211116222432/all-weeks-global.tsv"
LAUNCH_GATE = datetime(2021, 11, 17, 7, 59, 59, 999999, tzinfo=UTC)     # end of 2021-11-16, PST


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample; its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the real sample."""
    return list(_run(tmp_path, write_sample(tmp_path)).records)


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return NetflixTop10Adapter(raw_root, selection).run(run_id="test")


def _versions(run: AdapterRun, key: str) -> list[Record]:
    return sorted((record for record in run.records if record.logical_key == key),
                  key=lambda record: record.vintage_key)


# --- the Adapter on the real sample -------------------------------------------------------------

def test_the_launch_weeks_open_at_the_end_of_the_launch_day_as_first_prints(tmp_path: Path) -> None:
    """Week 2021-10-31 was first published with the site on 2021-11-16: its rows open at the end
    of that day in Pacific time, with the launch copy's values, as first prints; the copy of
    2021-12-08 that revised Bloodshot's hours is a version from its capture."""
    run = _run(tmp_path, write_sample(tmp_path))
    first, revised = _versions(run, "2021-10-31|Films (English)|8|Global")
    assert (first.payload["show_title"], first.payload["hours_viewed"]) == ("Bloodshot", 5_590_000)
    assert first.available_at == LAUNCH_GATE
    assert first.availability == AvailabilityEvidence("day", "source_declared_time", LAUNCH_POST, ZONE)
    assert first.payload["revised_not_first_print"] is False
    assert first.payload["since"] == "2021-11-16T22:24:32Z"
    assert revised.payload["hours_viewed"] == 5_600_000
    assert revised.available_at == datetime(2021, 12, 8, 4, 33, 57, tzinfo=UTC)
    # The capture is the evidence: the copy the Archive served (cut to the sample's weeks).
    assert revised.availability.basis == "exact_payload_capture"
    assert revised.availability.reference.startswith(copy_url("20211208043357", GLOBAL_TSV) + "#filtered=weeks=")
    assert revised.payload["revised_not_first_print"] is True
    # No row of a week the launch published opens before the launch gate.
    assert min(record.available_at for record in run.records if record.payload["week"] <= "2021-11-14") == LAUNCH_GATE


def test_the_countries_files_renamed_lists_are_the_same_lists(tmp_path: Path) -> None:
    """Regression (a leak): until the copies of 2021-12 the countries file named its lists "Films
    (English)" and "TV (English)". Keyed apart, every launch row showed twice, and the renamed
    copy's corrected titles opened at the launch gate, weeks before any copy printed them."""
    run = _run(tmp_path, write_sample(tmp_path))
    assert {record.payload["category"] for record in run.records if record.payload["country"] != "Global"} == \
        {"Films", "TV"}
    darkest, intruder = _versions(run, "2021-07-04|Films|10|AT")
    assert (darkest.payload["show_title"], darkest.available_at) == ("The Darkest Minds", LAUNCH_GATE)
    # The copy of 2021-12-08 03:30 that first printed the correction is cut (a Gap), so the
    # correction opens at the next whole copy.
    assert (intruder.payload["show_title"], intruder.available_at) == \
        ("The Intruder", datetime(2021, 12, 14, 16, 5, 49, tzinfo=UTC))
    # One key per week, list, rank and country: 5 weeks x 2 countries x 2 lists x 10 ranks.
    assert len({record.logical_key for record in run.records if record.payload["country"] != "Global"}) == 200


def test_a_week_published_after_the_launch_opens_at_its_tuesday(tmp_path: Path) -> None:
    """Week 2021-11-21 was published on Tuesday 2021-11-23: its rows open at the end of that day
    (PST), with the values of the first copy that holds it. The countries copy, captured six days
    later, holds the file written that Tuesday (Last-Modified 2021-11-23 19:41 GMT), so it is the
    first print; the global copy holds a file written 2021-12-07, so it is flagged."""
    run = _run(tmp_path, write_sample(tmp_path))
    for key, since, flagged in (("2021-11-21|Films|1|US", "2021-11-30T05:10:08Z", False),
                                ("2021-11-21|Films (English)|1|Global", "2021-12-08T04:33:57Z", True)):
        first = _versions(run, key)[0]
        assert first.available_at == datetime(2021, 11, 24, 7, 59, 59, 999999, tzinfo=UTC)
        assert (first.payload["since"], first.payload["revised_not_first_print"]) == (since, flagged)


def test_a_film_has_no_season_and_early_weeks_no_views(tmp_path: Path) -> None:
    """The files print "N/A" for a film's season: null. Views and runtime were first published
    for week 2023-06-18, so a copy printing them for an earlier week changes nothing: here the
    views-start copy with Bloodshot's week-2021-10-31 cells filled in, saved as a later copy."""
    selection = write_sample(tmp_path)
    run = _run(tmp_path, selection)
    assert _versions(run, "2021-10-31|Films (English)|8|Global")[0].payload["season_title"] is None
    assert _versions(run, "2021-10-31|TV (English)|1|Global")[0].payload["season_title"] == "You: Season 3"
    views_copy = selection["copies"]["global"][-1]
    body = read_copy(partial(load_capture, tmp_path), views_copy)
    row = next(line for line in body.split(b"\n") if line.startswith(b"2021-10-31\tFilms (English)\t8\t"))
    cells = row.split(b"\t")
    cells[6:8] = [b"1.85", b"3000000"]                    # runtime, weekly_views
    later = "wayback/20230622000000/all-weeks-global.tsv"
    url = copy_url("20230622000000", "https://www.netflix.com/tudum/top10/data/all-weeks-global.tsv")
    now = datetime(2026, 11, 13, tzinfo=UTC)
    record_capture(tmp_path, later, url, body.replace(row, b"\t".join(cells)), captured_at=now)
    record_capture(tmp_path, f"{later}.headers.json", url, b"{}\n", captured_at=now)
    rerun = _run(tmp_path, {**selection, "copies": {**selection["copies"], "global": [*selection["copies"]["global"], later]}})
    assert len(rerun.records) == len(run.records)


def test_views_begin_with_the_week_of_2023_06_18(tmp_path: Path) -> None:
    """The first week ranked by views, published on Tuesday 2023-06-20 (PDT); earlier weeks keep
    views null."""
    run = _run(tmp_path, write_sample(tmp_path))
    extraction = _versions(run, "2023-06-18|Films (English)|1|Global")[0]
    assert extraction.available_at == datetime(2023, 6, 21, 6, 59, 59, 999999, tzinfo=UTC)
    assert {key: extraction.payload[key] for key in ("show_title", "hours_viewed", "runtime", "views")} == \
        {"show_title": "Extraction 2", "hours_viewed": 88_400_000, "runtime": 2.0667, "views": 42_800_000}
    assert extraction.payload["revised_not_first_print"] is False
    assert not [record for record in run.records if record.payload["week"] < "2023-06-18" and record.payload["views"]]



def test_a_week_published_by_the_last_capture_day_that_no_copy_holds_is_a_gap(tmp_path: Path) -> None:
    """Read only up to 2021-12-15, week 2021-12-12 (published at the end of Tuesday 2021-12-14)
    is in no copy: the global copy of 2021-12-08 ends with 2021-12-05, and the countries copy of
    2021-12-14 was taken that morning, 08:05 PT, before the week was out. Week 2023-06-18 is
    not asked for: it was published after the last capture day."""
    selection = write_sample(tmp_path)
    early = {series: [name for name in names if name < "filtered/2022"] for series, names in selection["copies"].items()}
    run = _run(tmp_path, {**selection, "windows": selection["windows"][:1], "copies": early,
                          "filter": {**selection["filter"], "weeks": [*selection["filter"]["weeks"], "2021-12-12"]}})
    assert sorted((gap.reason, gap.time_range) for gap in run.gaps if gap.locator is None) == [
        ("week_not_captured:countries|2021-12-12", ("2021-12-12", "2021-12-12")),
        ("week_not_captured:global|2021-12-12", ("2021-12-12", "2021-12-12"))]

def _save_copy(raw_root: Path, served: str, body: bytes) -> str:
    """A countries copy saved as capture_copy saves one, sent without an encoding."""
    url, name = copy_url(served, COUNTRIES_TSV), f"wayback/{served}/all-weeks-countries.tsv"
    now = datetime(2026, 11, 13, tzinfo=UTC)
    record_capture(raw_root, name, url, body, captured_at=now, content_type="text/tab-separated-values")
    record_capture(raw_root, f"{name}.headers.json", url, b"{}\n", captured_at=now, content_type="application/json")
    return name


def test_a_copy_the_crawler_cut_is_a_gap_not_a_snapshot(tmp_path: Path) -> None:
    """Regression: the crawler cut six countries copies at 1 MiB, mid-row. Read as snapshots, a
    cut copy printed its last row with an empty title and deleted every row after the cut, and
    the next copy printed them all again as new versions."""
    selection = write_sample(tmp_path)
    assert [(gap.locator, gap.reason) for gap in _run(tmp_path, selection).gaps] == [
        (copy_url("20211208033056", COUNTRIES_TSV), "copy_incomplete:line 16969 has 3 of 8 fields")]
    # The sample's last countries copy of 2021 cut as the crawler cuts: mid-row, and at the line
    # where the United States' rows begin (the file is sorted by country), so it reads cleanly
    # but lacks lists the copy before had.
    whole = read_copy(partial(load_capture, tmp_path), selection["copies"]["countries"][-3])
    us = whole.index(b"\nUnited States\t")
    cuts = [_save_copy(tmp_path, "20211215000000", whole[:us + 40]),
            _save_copy(tmp_path, "20211215000001", whole[:us])]
    countries = selection["copies"]["countries"]
    run = _run(tmp_path, {**selection, "copies": {**selection["copies"], "countries": [*countries[:-2], *cuts, *countries[-2:]]}})
    assert [(gap.locator, gap.reason.split(",")[0]) for gap in run.gaps[1:]] == [
        (cuts[0], "copy_unreadable:line 82 has 6 of 8 fields"),
        (cuts[1], "copy_incomplete:8 lists of the copy before are missing")]
    assert not [record for record in run.records if record.payload["since"].startswith("2021-12-15")]
    assert len(run.records) == len(_run(tmp_path / "plain", write_sample(tmp_path / "plain")).records)


def test_a_copy_dated_before_its_newest_week_was_published_is_a_gap(tmp_path: Path) -> None:
    """A copy whose Last-Modified says its file was written before its newest week (here
    2021-11-21, published 2021-11-23) was published contradicts itself: trusted, it would mark
    its late first versions as first prints. The sample's countries copy of 2021-12-14, with the
    launch file's Last-Modified."""
    selection = write_sample(tmp_path)
    countries = selection["copies"]["countries"]
    last_of_2021 = countries.index("filtered/20211214160549/all-weeks-countries.tsv")
    url, name = copy_url("20211215000000", COUNTRIES_TSV), "wayback/20211215000000/all-weeks-countries.tsv"
    now = datetime(2026, 11, 13, tzinfo=UTC)
    record_capture(tmp_path, name, url, read_copy(partial(load_capture, tmp_path), countries[last_of_2021]),
                   captured_at=now)
    record_capture(tmp_path, f"{name}.headers.json", url,
                   b'{"x-archive-orig-last-modified": "Tue, 16 Nov 2021 20:48:07 GMT"}\n', captured_at=now)
    run = _run(tmp_path, {**selection, "copies": {**selection["copies"], "countries": [
        *countries[:last_of_2021 + 1], name, *countries[last_of_2021 + 1:]]}})
    assert [gap.reason for gap in run.gaps if gap.locator == name] == [
        "copy_written_before_its_weeks:Last-Modified 2021-11-16T20:48:07+00:00, week 2021-11-21 published 2021-11-23"]


# --- acquire: the listings, the picks and the completeness check ------------------------------

def _archive(monkeypatch: pytest.MonkeyPatch, copies: dict[str, bytes],
             digests: dict[str, str] | None = None) -> list[str]:
    """The Archive as a mock: a listing request gets the sample's saved listing of that URL, cut
    to the request's days (with ``digests`` replacing some rows' digests); a copy request gets
    ``copies[url]``, gzip-encoded as the Archive sends these files. Returns the URLs asked."""
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if str(request.url).startswith(CDX):
            params = request.url.params
            site = "top10" if "top10.netflix.com" in params["url"] else "tudum"
            series = "global" if params["url"].endswith("global.tsv") else "countries"
            header, *rows = json.loads((SAMPLE / f"wayback/cdx-{series}-{site}-20211116-20230625.json").read_text())
            kept = [[*row[:2], (digests or {}).get(row[0], row[2]), *row[3:]] for row in rows
                    if params["from"] <= row[0][:8] <= params["to"]]
            return httpx.Response(200, json=[header, *kept])
        return httpx.Response(200, content=iter([copies[str(request.url)]]),
                              headers={"content-type": "text/tab-separated-values", "content-encoding": "gzip"})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **options: client(transport=httpx.MockTransport(answer), **options))
    return asked


def _digest(body: bytes) -> str:
    return base64.b32encode(hashlib.sha1(body).digest()).decode()


@pytest.mark.parametrize(("cut", "problem"), [
    pytest.param(None, None, id="whole"),
    pytest.param(400, "line 402 has 2 of 7 fields", id="mid-row"),
    pytest.param(395, "1 lists without 10 ranks, e.g. 2021-09-12|TV (Non-English)|Global", id="inside-a-list"),
    pytest.param(760, "4 lists missing and 0 unexpected, e.g. Global|2021-07-04|Films (English)", id="between-weeks"),
])
def test_a_whole_copy_holds_every_list_of_every_week(cut: int | None, problem: str | None) -> None:
    """``copy_problem``, acquire's completeness check, on the global file's launch copy (800 rows,
    newest week first) whole and cut after ``cut`` rows: mid-row, at a line inside a list, and
    at the line where the oldest week begins."""
    lines = gzip.decompress(LAUNCH_GLOBAL_WIRE).split(b"\n")
    body = b"\n".join(lines) if cut is None else b"\n".join(lines[:cut + 1])
    if cut == 400:
        body += b"\n" + lines[cut + 1][:20]
    assert copy_problem(body, "global") == problem


def test_acquire_captures_each_new_content_and_keeps_out_a_cut_copy(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock) -> None:
    """The picks come from the Archive's listings of both URLs (the first capture of each run of
    equal content), each copy is saved as sent and dated by its listing row; a copy whose body is
    cut is listed as incomplete and not saved. Its digest is of the cut bytes, as the Archive's
    record of a cut body is."""
    whole, decoded = LAUNCH_GLOBAL_WIRE, gzip.decompress(LAUNCH_GLOBAL_WIRE)
    cut = gzip.compress(decoded[:decoded.index(b"\n2021-09-12\tTV (Non-English)\t5")], mtime=0)
    later = copy_url("20211117043447", GLOBAL_TSV)
    asked = _archive(monkeypatch, {copy_url("20211116222432", GLOBAL_TSV): whole, later: cut},
                     digests={"20211117043447": _digest(cut), "20211117043453": _digest(cut)})
    chosen = acquire(tmp_path, {"series": ["global"], "windows": [["2021-11-16", "2021-11-17"]]})
    assert chosen["copies"] == {"global": [LAUNCH_GLOBAL]}
    # Kept as sent: the bytes hash to the digest the Archive lists for this capture.
    assert (tmp_path / LAUNCH_GLOBAL).read_bytes() == whole
    assert _digest(whole) == "2JWRRDWKKA2MQ6KKJ7S64MBS6JNUKGX5"
    assert chosen["incomplete"] == [{"copy": later, "problem": "1 lists without 10 ranks, e.g. 2021-09-12|TV (Non-English)|Global"}]
    assert not (tmp_path / "wayback/20211117043447").exists() and chosen["unserved"] == []
    # Two listings (top10.netflix.com and Tudum) and the two captures; the third capture of the
    # window repeats the second's content and is not asked for.
    assert [url.startswith(CDX) for url in asked] == [True, True, False, False]
