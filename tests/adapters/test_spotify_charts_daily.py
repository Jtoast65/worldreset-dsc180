"""Spotify daily charts: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

import gzip
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.spotify_charts_daily.adapter import (
    KAGGLE_TAG,
    KWORB_TAG,
    SpotifyChartsDailyAdapter,
)
from worldreset.core.models import Record
from worldreset.core.time_rules import end_of_day

KAGGLE = """title,rank,date,artist,url,region,chart,trend,streams
Song One,1,2020-01-01,Artist One,https://open.spotify.com/track/abc123,us,top200,SAME,1000
Song Two,2,2020-01-01,Artist Two,https://open.spotify.com/track/def456,us,top200,MOVE_UP,
"""

KWORB = """<span class="pagetitle">Spotify Daily Chart - Global - 2020/01/01</span>
<table><tbody>
<tr><td class="np">1</td><td>=</td><td class="text mp"><div><a href="../artist/aaa.html">Adele</a> - <a href="../track/abc999.html">Easy On Me</a></div></td><td>6</td><td>1</td><td>(x4)</td><td>1,234,567</td></tr>
</tbody></table>
"""

LATER = KWORB.replace("1,234,567", "9")


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A Kaggle day and a kworb day, plus the next day with no chart."""
    record_capture(
        raw_root, "kaggle/us-top200-2020-01-01.csv",
        "https://example.test/kaggle/us-top200-2020-01-01.csv", KAGGLE.encode(),
        captured_at=datetime(1999, 1, 1, tzinfo=UTC), content_type="text/csv")
    record_capture(
        raw_root, "kworb/global-20200103.html", "https://example.test/kworb/global_daily.html",
        KWORB.encode(), captured_at=datetime(1999, 1, 1, tzinfo=UTC), content_type="text/html")
    return {
        "start_day": "2020-01-01", "end_day": "2020-01-02",
        "regions": ["us", "global"], "charts": ["top200"],
        "captures": [
            {"route": "kaggle", "filename": "kaggle/us-top200-2020-01-01.csv"},
            {"route": "kworb", "filename": "kworb/global-20200103.html",
             "captured_at": "2020-01-03T12:00:00Z"},
        ],
    }


def _by_key(records: list[Record]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = SpotifyChartsDailyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    found = _by_key(list(run.records))
    kaggle = found["2020-01-01|us|top200|1"]
    kworb = found["2020-01-01|global|top200|1"]
    assert kaggle.available_at == end_of_day(
        datetime(2020, 1, 1, tzinfo=UTC).date() + timedelta(days=1), "UTC")
    assert kaggle.license_tag == KAGGLE_TAG
    assert kaggle.payload["track_id"] == "abc123"
    assert kaggle.payload["streams"] == 1000
    assert found["2020-01-01|us|top200|2"].payload["streams"] is None
    assert kworb.available_at == datetime(2020, 1, 3, 12, tzinfo=UTC)
    assert kworb.license_tag == KWORB_TAG
    assert kworb.payload == {
        "date": "2020-01-01", "region": "global", "chart": "top200", "rank": 1,
        "track": "Easy On Me", "artist": "Adele", "streams": 1234567, "track_id": "abc999",
    }
    assert kworb.vintage_key == "1"
    assert {gap.reason for gap in run.gaps} == {
        "chart_not_captured:2020-01-02|us|top200",
        "chart_not_captured:2020-01-02|global|top200",
    }


def test_a_later_kworb_capture_of_the_same_chart_adds_nothing(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    record_capture(
        tmp_path, "kworb/global-later.html", "https://example.test/kworb/later.html",
        LATER.encode(), captured_at=datetime(2020, 1, 4, tzinfo=UTC), content_type="text/html")
    selection["captures"].append({
        "route": "kworb", "filename": "kworb/global-later.html",
        "captured_at": "2020-01-04T00:00:00Z",
    })
    run = SpotifyChartsDailyAdapter(tmp_path, selection).run(run_id="later")
    row = _by_key(list(run.records))["2020-01-01|global|top200|1"]
    assert row.payload["streams"] == 1234567
    assert row.available_at == datetime(2020, 1, 3, 12, tzinfo=UTC)
    assert len([record for record in run.records if record.logical_key == row.logical_key]) == 1


def test_the_earlier_evidence_wins_when_kaggle_and_kworb_share_a_row(tmp_path: Path) -> None:
    csv = KAGGLE.replace(",us,", ",global,")
    record_capture(tmp_path, "kaggle/global.csv", "https://example.test/global.csv", csv.encode(),
                   captured_at=datetime(1999, 1, 1, tzinfo=UTC), content_type="text/csv")
    record_capture(tmp_path, "kworb/same.html", "https://example.test/same.html", KWORB.encode(),
                   captured_at=datetime(1999, 1, 1, tzinfo=UTC), content_type="text/html")
    selection = {
        "start_day": "2020-01-01", "end_day": "2020-01-01",
        "regions": ["global"], "charts": ["top200"],
        "captures": [
            {"route": "kworb", "filename": "kworb/same.html", "captured_at": "2020-01-03T12:00:00Z"},
            {"route": "kaggle", "filename": "kaggle/global.csv"},
        ],
    }
    run = SpotifyChartsDailyAdapter(tmp_path, selection).run(run_id="both")
    row = _by_key(list(run.records))["2020-01-01|global|top200|1"]
    assert row.payload["track"] == "Song One"
    assert row.license_tag == KAGGLE_TAG
    assert row.available_at == end_of_day(datetime(2020, 1, 2, tzinfo=UTC).date(), "UTC")


def test_a_missing_or_gzipped_file_is_a_gap_or_a_record(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["captures"].append({"route": "kworb", "filename": "kworb/missing.html",
                                  "captured_at": "2020-01-05T00:00:00Z"})
    record_capture(
        tmp_path, "kworb/gzipped.html", "https://example.test/gzipped.html",
        gzip.compress(KWORB.replace("2020/01/01", "2020/01/02").encode()),
        captured_at=datetime(1999, 1, 1, tzinfo=UTC), content_type="text/html")
    selection["captures"].append({"route": "kworb", "filename": "kworb/gzipped.html",
                                  "captured_at": "2020-01-04T00:00:00Z"})
    run = SpotifyChartsDailyAdapter(tmp_path, selection).run(run_id="gzip")
    assert any(gap.reason == "snapshot_invalid" and gap.locator == "kworb/missing.html"
               for gap in run.gaps)
    assert _by_key(list(run.records))["2020-01-02|global|top200|1"].payload["streams"] == 1234567


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample."""
    return list(SpotifyChartsDailyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
