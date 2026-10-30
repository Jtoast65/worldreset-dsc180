"""Rotten Tomatoes: era extractors, collapse on scores, rejected pages, and a film with no capture."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from worldreset.adapters.capture import record_capture
from worldreset.adapters.rotten_tomatoes_scores.adapter import RottenTomatoesScoresAdapter
from worldreset.core.models import Record, reason_code

ERA_2017 = b"""<title>Get Out - Rotten Tomatoes</title>
<span class="meter-value"><span>99%</span></span>
<span class="meter-value"><span>86%</span></span>
Reviews Counted: 300"""
ERA_2023 = b"""<title>Oppenheimer - Rotten Tomatoes</title>
<score-board tomatometerscore="93" tomatometerstate="certified-fresh" audiencescore="" audiencestate="">
</score-board>
{"ratingCount":215}"""
ERA_2023_LATER = b"""<title>Oppenheimer - Rotten Tomatoes</title>
<score-board tomatometerscore="93" tomatometerstate="certified-fresh" audiencescore="91" audiencestate="upright">
</score-board>
{"ratingCount":460}"""
ERA_2025 = b"""<title>Example Film - Rotten Tomatoes</title>
<media-scorecard criticsScore="88" audienceScore="75"></media-scorecard>
Popcornmeter verified audience"""
BOT = b"<html>Attention captcha required</html>"
SAME = ERA_2023_LATER


def _save(raw_root: Path, filename: str, body: bytes) -> None:
    record_capture(raw_root, filename, f"https://web.archive.org/web/20200101000000id_/{filename}", body,
                   captured_at=datetime(2026, 10, 29, tzinfo=UTC), content_type="text/html")


def write_sample(raw_root: Path) -> dict:
    """One film across two score states, a repeated capture, a 2017 page, a 2025 page, and a bot wall."""
    _save(raw_root, "get-out/a.html", ERA_2017)
    _save(raw_root, "oppenheimer/a.html", ERA_2023)
    _save(raw_root, "oppenheimer/b.html", ERA_2023_LATER)
    _save(raw_root, "oppenheimer/c.html", SAME)
    _save(raw_root, "example/a.html", ERA_2025)
    _save(raw_root, "blocked/a.html", BOT)
    return {
        "films": [
            {"path": "m/get_out", "aliases": ["m/get-out-2017"]},
            {"path": "m/oppenheimer_2023", "aliases": []},
            {"path": "m/example", "aliases": []},
            {"path": "m/blocked", "aliases": []},
            {"path": "m/missing", "aliases": []},
        ],
        "captures": [
            {"path": "m/get-out-2017", "filename": "get-out/a.html", "captured_at": "2017-03-01T12:00:00Z"},
            {"path": "m/oppenheimer_2023", "filename": "oppenheimer/a.html", "captured_at": "2023-07-21T03:05:29Z"},
            {"path": "m/oppenheimer_2023", "filename": "oppenheimer/b.html", "captured_at": "2023-09-01T14:28:05Z"},
            {"path": "m/oppenheimer_2023", "filename": "oppenheimer/c.html", "captured_at": "2023-09-02T14:28:05Z"},
            {"path": "m/example", "filename": "example/a.html", "captured_at": "2025-06-01T00:00:00Z"},
            {"path": "m/blocked", "filename": "blocked/a.html", "captured_at": "2024-01-01T00:00:00Z"},
            {"path": "m/missing", "filename": "missing/a.html", "captured_at": "2024-01-01T00:00:00Z"},
        ],
    }


def test_scores_follow_the_capture_and_identical_extracts_collapse(tmp_path: Path) -> None:
    run = RottenTomatoesScoresAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    by_id = {record.record_id: record for record in run.records}
    early = by_id["rotten-tomatoes-scores:m/oppenheimer_2023:2023-07-21T03:05:29Z"]
    later = by_id["rotten-tomatoes-scores:m/oppenheimer_2023:2023-09-01T14:28:05Z"]
    assert early.available_at == datetime(2023, 7, 21, 3, 5, 29, tzinfo=UTC)
    assert early.payload["tomatometer"] == 93
    assert early.payload["audience_score"] is None
    assert early.payload["review_count"] == 215
    assert early.payload["certified"] is True
    assert later.payload["audience_score"] == 91
    assert later.payload["review_count"] == 460
    assert "2023-09-02" not in "".join(by_id)
    get_out = by_id["rotten-tomatoes-scores:m/get_out:2017-03-01T12:00:00Z"]
    assert get_out.payload["tomatometer"] == 99
    assert get_out.payload["audience_score"] == 86
    assert get_out.payload["review_count"] == 300
    example = by_id["rotten-tomatoes-scores:m/example:2025-06-01T00:00:00Z"]
    assert (example.payload["tomatometer"], example.payload["audience_score"]) == (88, 75)
    assert example.payload["audience_verified"] is True
    assert run.manifest.extras["rejected_captures"]["bot_wall"] == 1
    assert any(reason_code(gap.reason) == "no_usable_capture" and gap.locator == "m/blocked" for gap in run.gaps)
    assert any(gap.locator == "missing/a.html" for gap in run.gaps)


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample, one payload kind, every table column set."""
    return list(RottenTomatoesScoresAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
