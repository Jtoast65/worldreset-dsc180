"""Spotify weekly charts: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.spotify_charts_weekly.adapter import (
    LICENSE_TAG,
    SpotifyChartsWeeklyAdapter,
)
from worldreset.core.models import Record

FIRST = {
    "chartEntryViewResponses": [
        {"displayChart": {"date": "2021-11-04",
                          "chartMetadata": {"alias": "REGIONAL_GLOBAL_WEEKLY", "entityType": "TRACK"}},
         "entries": [{"chartEntryData": {"currentRank": 1},
                      "trackMetadata": {"trackName": "Easy On Me", "artists": [{"name": "Adele"}]}}]},
        {"displayChart": {"date": "2021-11-04",
                          "chartMetadata": {"alias": "ALBUM_GLOBAL_WEEKLY", "entityType": "ALBUM"}},
         "entries": [{"chartEntryData": {"currentRank": 1},
                      "albumMetadata": {"albumName": "30", "artists": [{"name": "Adele"}]}}]},
        {"displayChart": {"date": "2021-11-04",
                          "chartMetadata": {"alias": "ARTIST_GLOBAL_WEEKLY", "entityType": "ARTIST"}},
         "entries": [{"chartEntryData": {"currentRank": 1},
                      "artistMetadata": {"artistName": "Adele"}}]},
    ],
}

REVISED = {
    "chartEntryViewResponses": [
        {"displayChart": {"date": "2021-11-04",
                          "chartMetadata": {"alias": "REGIONAL_GLOBAL_WEEKLY", "entityType": "TRACK"}},
         "entries": [{"chartEntryData": {"currentRank": 1},
                      "trackMetadata": {"trackName": "Different Song", "artists": [{"name": "Other"}]}}]},
    ],
}

NEXT = {
    "chartEntryViewResponses": [
        {"displayChart": {"date": "2021-11-11",
                          "chartMetadata": {"entityType": "TRACK"}},
         "entries": [{"chartEntryData": {"currentRank": 1},
                      "trackMetadata": {"trackName": "Next Week", "artists": [{"name": "Someone"}]}}]},
    ],
}


def _save(raw_root: Path, filename: str, body: dict[str, Any]) -> None:
    record_capture(raw_root, filename, f"https://example.test/{filename}",
                   json.dumps(body).encode(), captured_at=datetime(1999, 1, 1, tzinfo=UTC),
                   content_type="application/json")


def write_sample(raw_root: Path) -> dict[str, Any]:
    """One chart week, a later copy of that same week, and a week with no capture."""
    _save(raw_root, "weekly/first.json", FIRST)
    _save(raw_root, "weekly/revised.json", REVISED)
    return {
        "weeks": ["2021-11-04", "2021-11-11"],
        "captures": [
            {"filename": "weekly/revised.json", "captured_at": "2021-11-18T00:00:00Z",
             "url": "https://example.test/weekly/revised.json"},
            {"filename": "weekly/first.json", "captured_at": "2021-11-10T16:47:54Z",
             "url": "https://example.test/weekly/first.json"},
        ],
    }


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = SpotifyChartsWeeklyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    found = {record.logical_key: record for record in run.records}
    song = found["2021-11-04|songs|1"]
    assert song.available_at == datetime(2021, 11, 10, 16, 47, 54, tzinfo=UTC)
    assert song.payload["name"] == "Easy On Me"
    assert song.payload["artist"] == "Adele"
    assert "streams" not in song.payload
    assert song.license_tag == LICENSE_TAG
    assert song.vintage_key == "1"
    assert found["2021-11-04|albums|1"].payload["name"] == "30"
    assert found["2021-11-04|artists|1"].payload["artist"] == ""
    assert len(run.records) == 3
    assert [gap.reason for gap in run.gaps] == ["chart_not_captured:2021-11-11"]


def test_a_new_week_opens_at_the_capture_that_shows_it(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    _save(tmp_path, "weekly/next.json", NEXT)
    selection["captures"].append({"filename": "weekly/next.json", "captured_at": "2021-11-20T00:00:00Z",
                                  "url": "https://example.test/weekly/next.json"})
    selection["weeks"] = ["2021-11-04", "2021-11-11"]
    run = SpotifyChartsWeeklyAdapter(tmp_path, selection).run(run_id="next")
    row = {record.logical_key: record for record in run.records}["2021-11-11|songs|1"]
    assert row.available_at == datetime(2021, 11, 20, tzinfo=UTC)
    assert row.payload["name"] == "Next Week"
    assert run.gaps == ()


def test_a_missing_file_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["captures"].append({"filename": "weekly/gone.json", "captured_at": "2021-11-21T00:00:00Z"})
    run = SpotifyChartsWeeklyAdapter(tmp_path, selection).run(run_id="gone")
    assert any(gap.reason == "snapshot_invalid" and gap.locator == "weekly/gone.json" for gap in run.gaps)
    assert len(run.records) == 3


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample."""
    return list(SpotifyChartsWeeklyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
