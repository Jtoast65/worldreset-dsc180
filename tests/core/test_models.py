import json
from datetime import UTC, datetime

import pytest

from worldreset.core.models import (
    AdapterRun,
    AdapterRunManifest,
    AvailabilityEvidence,
    Gap,
    RawCaptureEntry,
    Record,
)


def test_evidence_requires_real_precision_basis_and_zone():
    with pytest.raises(ValueError, match="precision"):
        AvailabilityEvidence("minute", "exact_payload_capture", "capture")
    with pytest.raises(ValueError, match="basis"):
        AvailabilityEvidence("exact", "guess", "capture")
    with pytest.raises(ValueError, match="Source-local zone"):
        AvailabilityEvidence("day", "source_declared_time", "page")
    with pytest.raises(ValueError, match="unknown Source-local zone"):
        AvailabilityEvidence("month", "source_declared_time", "page", "Bogus/Zone")
    AvailabilityEvidence("day", "source_declared_time", "page", "America/New_York")
    AvailabilityEvidence("exact", "exact_payload_capture", "capture", None)


def test_record_rejects_naive_availability():
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        Record(
            "r", "news", "news", "story", "v1", None,
            datetime(2026, 9, 29).replace(tzinfo=None),  # noqa: DTZ001 - intentionally naive
            AvailabilityEvidence("exact", "exact_payload_capture", "capture"),
            "text", {"title": "a"}, {}, "public",
        )


def test_record_accepts_exact_utc_capture_without_source_zone():
    record = Record(
        "r", "news", "news", "story", "v1", None,
        datetime(2026, 9, 29, tzinfo=UTC),
        AvailabilityEvidence("exact", "exact_payload_capture", "capture"),
        "text", {"title": "a"}, {}, "public",
    )
    assert record.available_at.tzinfo == UTC


def test_adapter_run_manifest_survives_plain_json():
    captured = datetime(2026, 9, 29, tzinfo=UTC)
    run = AdapterRun(
        "run", "news", {"start_day": "2026-08-01"},
        (Record("r", "news", "news", "story", "v1", None, captured,
                AvailabilityEvidence("exact", "exact_payload_capture", "capture"),
                "text", {"title": "a"}, {}, "public"),),
        gaps=(Gap("news", "row=2", "article_body_missing", time_range=("2026-08-01", "2026-08-01")),),
        adapter_version="news-v1",
        raw_captures=(RawCaptureEntry("day.parquet", "a" * 64, 9, captured, "https://example.test"),),
        raw_only_rows=1, complete_coverage_frontier=captured, extras={"rule_version": "r1"},
    )
    manifest = run.manifest
    assert AdapterRunManifest.from_json(json.loads(json.dumps(manifest.as_json()))) == manifest
    assert manifest.counts.gaps_by_reason == {"article_body_missing": 1}


def test_adapter_run_refuses_untyped_or_repeated_raw_captures_and_naive_frontier():
    entry = RawCaptureEntry("x", "a" * 64, 1, datetime(2026, 9, 29, tzinfo=UTC), "https://example.test")
    with pytest.raises(TypeError, match="RawCaptureEntry"):
        AdapterRun("run", "news", {}, (), raw_captures=({"locator": "x"},))
    with pytest.raises(ValueError, match="listed once"):
        AdapterRun("run", "news", {}, (), raw_captures=(entry, entry))
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        AdapterRun("run", "news", {}, (), complete_coverage_frontier=datetime(2026, 9, 29))  # noqa: DTZ001
    with pytest.raises(ValueError, match="SHA-256"):
        RawCaptureEntry("x", "not-a-digest", 1, datetime(2026, 9, 29, tzinfo=UTC), "https://example.test")
