"""Small synthetic captures test forecast-news time (end of capture day) and coverage boundaries."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from worldreset.adapters.forecast_news.adapter import ForecastNewsAdapter, NewsSelection
from worldreset.core.models import Record

CAPTURE_FINISHED = "2026-09-29T13:46:24Z"


def article(article_id: str, day: str, *, text: str | None = "Complete body") -> dict:
    return {
        "id": article_id, "title": "Synthetic title", "source": "example.test",
        "date": day, "date_publish": "2026-08-30", "url": f"https://example.test/{article_id}",
        "content": text, "authors": ["Fixture Writer"], "description": "Synthetic description",
    }


def capture(root: Path, batches: dict[str, list[dict]], *, finished: str = CAPTURE_FINISHED) -> None:
    files = []
    for day, rows in batches.items():
        relative = f"{day.replace('-', '/')}/articles_b0000.parquet"
        path = root / relative
        path.parent.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist(rows), path)
        files.append({"path": relative, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                      "bytes": path.stat().st_size})
    (root / "_manifest.json").write_text(json.dumps({
        "revision": "synthetic-revision", "download_finished_utc": finished,
        "files": files,
    }))


def write_sample(raw_root: Path) -> dict:
    """Two capture days and their bulk manifest (the registry's manifest contract)."""
    capture(raw_root, {"2026-08-01": [article("a", "2026-08-01")],
                       "2026-08-02": [article("b", "2026-08-02")]})
    return {"start_day": "2026-08-01", "end_day": "2026-08-02"}


def run(root: Path, start: str, end: str, *, zone: str | None = None):
    selection = NewsSelection(date.fromisoformat(start), date.fromisoformat(end),
                              zone, "fixture:source-zone" if zone else None)
    return ForecastNewsAdapter(root, selection).run(run_id="fixture-run")


def test_capture_day_ends_at_its_last_utc_moment(tmp_path: Path) -> None:
    capture(tmp_path, {"2026-08-01": [article("a", "2026-08-01")]})
    first = run(tmp_path, "2026-08-01", "2026-08-01")
    second = run(tmp_path, "2026-08-01", "2026-08-01")
    record = first.records[0]
    assert record.record_id == second.records[0].record_id == "forecast-news:a"
    # Precise to the day: the last moment of the capture day, not the later download.
    assert record.available_at == datetime(2026, 8, 1, 23, 59, 59, 999999, tzinfo=UTC)
    assert record.availability.basis == "source_declared_time"
    assert (record.availability.precision, record.availability.source_local_zone) == ("day", "UTC")
    assert record.payload["claimed_published_on"] == "2026-08-30"     # content, never the gate
    assert record.provenance["acquired_at"] == "2026-09-29T13:46:24+00:00"   # upper bound kept
    # Complete through the end of the selected day: the last moment its articles can open.
    assert first.complete_coverage_frontier == datetime(2026, 8, 1, 23, 59, 59, 999999, tzinfo=UTC)
    # `date` is the verified UTC day of the CC-NEWS capture: evidence, not an assumption gap.
    assert record.availability.reference.endswith("zone=cc-news-warc-date-utc-day:verified-2026-10-06")
    assert not first.gaps
    # The dataset's own license basis: its Apache-2.0 tag, CC-NEWS credited, publisher and URL kept.
    assert record.license_tag == "shash42-forecast-news:apache-2.0:credit-CC-NEWS-keep-publisher-url"
    assert record.payload["publisher"] and record.payload["url"]


def test_earlier_download_is_a_tighter_bound_than_the_day_end(tmp_path: Path) -> None:
    capture(tmp_path, {"2026-08-01": [article("a", "2026-08-01")]}, finished="2026-08-01T10:00:00Z")
    record = run(tmp_path, "2026-08-01", "2026-08-01").records[0]
    assert record.available_at == datetime(2026, 8, 1, 10, tzinfo=UTC)
    assert record.availability.basis == "exact_payload_capture"


def test_validated_local_day_ends_at_its_last_moment_in_source_zone(tmp_path: Path) -> None:
    capture(tmp_path, {"2026-08-01": [article("a", "2026-08-01")]})
    result = run(tmp_path, "2026-08-01", "2026-08-01", zone="America/Los_Angeles")
    record = result.records[0]
    assert record.available_at == datetime(2026, 8, 2, 6, 59, 59, 999999, tzinfo=UTC)
    assert record.availability.precision == "day"
    assert record.availability.source_local_zone == "America/Los_Angeles"
    assert result.complete_coverage_frontier == datetime(2026, 8, 2, 6, 59, 59, 999999, tzinfo=UTC)
    assert not result.gaps


def test_bad_row_keeps_good_neighbor_and_blocks_coverage_frontier(tmp_path: Path) -> None:
    capture(tmp_path, {"2026-08-01": [
        article("good", "2026-08-01"), article("no-body", "2026-08-01", text=None),
        article("wrong-day", "2026-08-02"), article("bad-day", "not-a-date"),
    ]})
    result = run(tmp_path, "2026-08-01", "2026-08-02", zone="America/Los_Angeles")
    assert [record.logical_key for record in result.records] == ["good"]
    counts = result.manifest.counts
    assert (counts.expected_records, counts.emitted_records, counts.raw_only_rows) == (None, 1, 3)
    assert result.complete_coverage_frontier is None       # the first selected day has gaps
    assert {gap.reason for gap in result.gaps} >= {
        "article_body_missing", "capture_day_mismatch_or_invalid", "expected_artifact_missing",
    }


def test_same_native_id_with_changed_body_is_unordered_and_raw_only(tmp_path: Path) -> None:
    first = article("same", "2026-08-01")
    changed = {**first, "content": "An edit with no native version identity"}
    capture(tmp_path, {"2026-08-01": [first, first, changed]})
    result = run(tmp_path, "2026-08-01", "2026-08-01", zone="America/Los_Angeles")
    assert not result.records
    # The identical copy collapses; the first and the changed copy are both set aside.
    assert (result.manifest.counts.duplicate_copies, result.raw_only_rows) == (1, 2)
    assert [gap.reason for gap in result.gaps] == ["conflicting_native_identity"]


def test_gap_locator_uses_row_number_within_each_artifact(tmp_path: Path) -> None:
    capture(tmp_path, {
        "2026-08-01": [article("first", "2026-08-01")],
        "2026-08-02": [article("no-body", "2026-08-02", text=None)],
    })
    result = run(tmp_path, "2026-08-01", "2026-08-02", zone="America/Los_Angeles")
    body_gap = next(gap for gap in result.gaps if gap.reason == "article_body_missing")
    assert body_gap.locator == "2026/08/02/articles_b0000.parquet#row=1"
    # Complete through 2026-08-01 (Los Angeles): the end of the day before the first gap.
    assert result.complete_coverage_frontier == datetime(2026, 8, 2, 6, 59, 59, 999999, tzinfo=UTC)
    assert result.discovery_cursor == "2026-08-02"


def test_changed_capture_bytes_do_not_pass_manifest_check(tmp_path: Path) -> None:
    capture(tmp_path, {"2026-08-01": [article("a", "2026-08-01")]})
    path = tmp_path / "2026/08/01/articles_b0000.parquet"
    path.write_bytes(path.read_bytes() + b"changed")
    result = run(tmp_path, "2026-08-01", "2026-08-01")
    assert not result.records
    assert any(gap.reason.startswith("invalid_artifact") for gap in result.gaps)


def test_a_day_file_cut_to_a_sample_is_listed_under_its_cut_and_is_a_gap(tmp_path: Path) -> None:
    """A manifest as for samples/forecast-news/: the cut file names its own url, and
    the run records its day as a Gap, so the frontier stops before the day it covers in part."""
    capture(tmp_path, {"2026-08-01": [article("a", "2026-08-01")],
                       "2026-08-02": [article("b", "2026-08-02")]})
    whole = run(tmp_path, "2026-08-01", "2026-08-02")
    assert whole.complete_coverage_frontier == datetime(2026, 8, 2, 23, 59, 59, 999999, tzinfo=UTC)
    manifest_path = tmp_path / "_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    cut_path = "2026/08/02/articles_b0000.parquet"
    cut_url = f"https://example.test/resolve/synthetic-revision/{cut_path}#subsample=1-of-40,seed=7"
    manifest["files"][1]["url"] = cut_url
    manifest["subsample"] = {"files": [{"path": cut_path, "rows": 1, "source_rows": 40, "seed": 7}]}
    manifest_path.write_text(json.dumps(manifest))

    result = run(tmp_path, "2026-08-01", "2026-08-02")
    assert sorted(record.record_id for record in result.records) == ["forecast-news:a", "forecast-news:b"]
    assert [(gap.locator, gap.reason, gap.time_range) for gap in result.gaps] == [
        (cut_url, "day_file_subsampled", ("2026-08-02", "2026-08-02"))]
    assert result.complete_coverage_frontier == datetime(2026, 8, 1, 23, 59, 59, 999999, tzinfo=UTC)
    # The cut is listed under its own URL; a whole day file keeps the dataset's.
    assert {entry.locator: entry.url for entry in result.raw_captures} == {
        "2026/08/01/articles_b0000.parquet": "https://huggingface.co/datasets/shash42/forecast-news/"
                                             "resolve/synthetic-revision/2026/08/01/articles_b0000.parquet",
        cut_path: cut_url}

    # A cut file without its own url would be listed under bytes the dataset does not serve.
    del manifest["files"][1]["url"]
    manifest_path.write_text(json.dumps(manifest))
    result = run(tmp_path, "2026-08-01", "2026-08-02")
    assert [record.record_id for record in result.records] == ["forecast-news:a"]
    assert [gap.reason for gap in result.gaps] == [
        "invalid_artifact:a day file cut to a sample needs its own url naming the cut"]


def test_local_zone_requires_explicit_source_evidence() -> None:
    with pytest.raises(ValueError, match="source evidence"):
        NewsSelection(date(2026, 8, 1), date(2026, 8, 1), "UTC")


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from a tiny synthetic capture, one of each payload kind.

    ``tests/adapters/test_registry.py`` projects them through ``SPEC.shape``: the Source package
    contract that catches a declared payload shape the Adapter does not emit."""
    capture(tmp_path, {"2026-08-01": [article("a", "2026-08-01")]})
    return list(run(tmp_path, "2026-08-01", "2026-08-01").records)
