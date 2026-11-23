"""Spotify weekly charts: the real sample (the endpoint's four copies of 2021-11-10..11, which all
show the week ending 2021-11-04) and copies made from it."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.spotify_charts_weekly.adapter import (
    ENDPOINT,
    LICENSE_TAG,
    SpotifyChartsWeeklyAdapter,
)
from worldreset.adapters.wayback import copy_url, read_copy
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "spotify-charts-weekly"
FIRST = "wayback/20211110164754/charts.json"
NOW = datetime(2026, 11, 13, tzinfo=UTC)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample (samples/spotify-charts-weekly); its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the real sample: songs, albums and artists of one week."""
    return list(SpotifyChartsWeeklyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return SpotifyChartsWeeklyAdapter(raw_root, selection).run(run_id="test")


def _payload(raw_root: Path) -> dict[str, Any]:
    """The first copy's payload, decoded."""
    return json.loads(read_copy(partial(load_capture, raw_root), FIRST))


def _save_copy(raw_root: Path, served: str, payload: dict[str, Any], *, requested: str | None = None) -> str:
    """A copy saved as capture_copy saves one: under the capture the Archive served."""
    url = copy_url(served, ENDPOINT)
    name = f"wayback/{served}/charts.json"
    record_capture(raw_root, name, requested or url, json.dumps(payload).encode(), captured_at=NOW,
                   content_type="application/json", final_url=url)
    record_capture(raw_root, f"{name}.headers.json", requested or url,
                   b'{"content-type": "application/json"}\n', captured_at=NOW,
                   content_type="application/json", final_url=url)
    return name


def test_a_chart_week_opens_at_the_first_copy_that_shows_it(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    found = {record.logical_key: record for record in run.records}
    # Four copies show the week ending 2021-11-04; the first, 2021-11-10 16:47:54, opens it and
    # the three later ones add nothing.
    assert len(run.records) == 150
    assert {record.available_at for record in run.records} == {datetime(2021, 11, 10, 16, 47, 54, tzinfo=UTC)}
    song = found["2021-11-04|songs|1"]
    assert song.payload == {"week": "2021-11-04", "chart": "songs", "rank": 1, "name": "Easy On Me",
                            "artist": "Adele", "uri": "spotify:track:0gplL1WMoJ6iYaPgMCL0gX"}
    assert song.provenance["url"] == copy_url("20211110164754", ENDPOINT)
    assert song.license_tag == LICENSE_TAG and song.vintage_key == "1"
    assert found["2021-11-04|artists|1"].payload["artist"] == ""
    assert found["2021-11-04|albums|1"].payload["uri"].startswith("spotify:album:")


def test_every_selected_week_and_chart_without_a_copy_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    # No copy of 2021-11-10..25 shows the week ending 2021-11-11 (the next capture is 2022-01-04).
    assert [(gap.reason, gap.time_range) for gap in _run(tmp_path, selection).gaps] == [
        (f"chart_not_captured:2021-11-11|{chart}", ("2021-11-11", "2021-11-11"))
        for chart in ("songs", "albums", "artists")]
    # A rank a copy lacks is a Gap too.
    payload = _payload(tmp_path)
    del payload["chartEntryViewResponses"][0]["entries"][6]
    other = tmp_path / "rank-missing"
    write_sample(other)
    copy = _save_copy(other, "20211110100000", payload)
    gaps = [gap.reason for gap in _run(other, {**selection, "copies": [copy]}).gaps]
    assert "rank_missing:2021-11-04|songs|7" in gaps


def test_a_chart_one_copy_still_shows_from_last_week_opens_at_the_next_copy(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    # The first copy shows this week's songs but last week's albums; the next copy shows this
    # week's albums, which open there and are not dropped as a week already seen.
    payload = _payload(tmp_path)
    for block in payload["chartEntryViewResponses"]:
        if block["displayChart"]["chartMetadata"]["alias"] == "ALBUM_GLOBAL_WEEKLY":
            block["displayChart"]["date"] = "2021-10-28"
    other = tmp_path / "late-albums"
    write_sample(other)
    copies = [_save_copy(other, "20211110100000", payload), _save_copy(other, "20211110110000", _payload(tmp_path))]
    run = _run(other, {**selection, "start_week": "2021-10-28", "end_week": "2021-11-04", "copies": copies})
    opened = {record.logical_key: record.available_at for record in run.records}
    assert opened["2021-11-04|songs|1"] == datetime(2021, 11, 10, 10, tzinfo=UTC)
    assert opened["2021-10-28|albums|1"] == datetime(2021, 11, 10, 10, tzinfo=UTC)
    assert opened["2021-11-04|albums|1"] == datetime(2021, 11, 10, 11, tzinfo=UTC)
    assert len(run.records) == 200


def test_a_copy_is_dated_by_the_capture_served(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    # Asked for 2021-11-10 09:00:00, the Archive sent the copy of 10:00:00 (saved under it).
    copy = _save_copy(tmp_path, "20211110100000", _payload(tmp_path), requested=copy_url("20211110090000", ENDPOINT))
    run = _run(tmp_path, {**selection, "copies": [copy]})
    assert {record.available_at for record in run.records} == {datetime(2021, 11, 10, 10, tzinfo=UTC)}


def test_an_unreadable_copy_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    error = _save_copy(tmp_path, "20211112000000", {"error": "rate limited"})
    run = _run(tmp_path, {**selection, "copies": [*selection["copies"], error, "wayback/20211113000000/charts.json"],
                          "unserved": [copy_url("20211114000000", ENDPOINT)]})
    assert {(gap.locator, gap.reason) for gap in run.gaps} >= {
        (error, "copy_unreadable:no chartEntryViewResponses"),
        ("wayback/20211113000000/charts.json", "capture_missing"),
        (copy_url("20211114000000", ENDPOINT), "copy_not_served")}
    assert len(run.records) == 150


@pytest.mark.parametrize(("change", "error"), [
    pytest.param({"start_week": "2021-11-05"}, ValueError, id="not-a-thursday"),
    pytest.param({"start_week": "2021-11-18"}, ValueError, id="reversed"),
    pytest.param({"end_week": None}, TypeError, id="missing-end"),
])
def test_a_selection_of_weeks_must_name_thursdays(tmp_path: Path, change: dict[str, Any],
                                                  error: type[Exception]) -> None:
    with pytest.raises(error):
        _run(tmp_path, {**write_sample(tmp_path), **change})
