"""The run recorder: Raw-capture checksums, the conflicting-duplicate rule and the frontier."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

CAPTURED = datetime(2026, 9, 30, 12, tzinfo=UTC)
DAYS = [date(2026, 8, 1), date(2026, 8, 2), date(2026, 8, 3)]


def recorder(tmp_path: Path | None = None, **declared) -> RunRecorder:
    return RunRecorder("demo-feed", "demo-feed-v1", run_id="run", selection={"days": 3},
                       raw_root=tmp_path, **declared)


def record(identifier: str, when: datetime, *, license_tag: str = "public", title: str = "t") -> Record:
    return Record(f"demo-feed:{identifier}", "demo-feed", "dated_document_stream", identifier,
                  "source-row", None, when, AvailabilityEvidence("exact", "direct_public_time", "ref"),
                  "text", {"title": title}, {}, license_tag)


def windowed(tmp_path: Path, *, captured_at: datetime = CAPTURED) -> RunRecorder:
    """A run over the three DAYS that read one capture, taken at ``captured_at``."""
    raw_root = tmp_path / captured_at.strftime("%Y%m%dT%H%M%S")
    record_capture(raw_root, "days.json", "https://example.test/days", b"[]", captured_at=captured_at)
    run = recorder(raw_root)
    run.window({day.isoformat(): end_of_day(day, "UTC") for day in DAYS})
    run.load("days.json")
    return run


def test_conflicting_copies_drop_every_copy_and_identical_copies_collapse() -> None:
    run = recorder()
    articles = run.native_copies()
    articles.add("a", "same", "a-first")
    articles.add("a", "same", "a-again")            # identical: collapses into the first
    articles.add("b", "one", "b-first")
    articles.add("b", "other", "b-changed")         # disagrees: both copies are set aside
    articles.add("b", "one", "b-late")              # a later copy of a conflicting identity
    assert articles.kept() == ["a-first"]
    assert articles.get("b") is None and articles.conflicting("b")
    result = run.finish()
    assert [(gap.locator, gap.reason) for gap in result.gaps] == [("b", "conflicting_native_identity")]
    assert (result.duplicate_copies, result.raw_only_rows) == (1, 3)


def test_frontier_ends_the_day_before_the_first_day_with_a_gap(tmp_path: Path) -> None:
    complete = windowed(tmp_path)
    assert complete.finish().complete_coverage_frontier == end_of_day(DAYS[2], "UTC")

    late_gap = windowed(tmp_path)
    late_gap.gap("2026/08/03.parquet", "expected_artifact_missing", time_range=("2026-08-03", "2026-08-03"))
    late_gap.raw_only_row("2026/08/02.parquet#row=4", "article_body_missing",
                          time_range=("2026-08-02", "2026-08-02"))
    assert late_gap.finish().complete_coverage_frontier == end_of_day(DAYS[0], "UTC")

    # A Gap may name its day explicitly when its time range is finer (a missing slot).
    slot = windowed(tmp_path)
    slot.gap("slot", "missing_kline_interval", time_range=("2026-08-03T05:00:00+00:00",) * 2,
             period="2026-08-03")
    assert slot.finish().complete_coverage_frontier == end_of_day(DAYS[1], "UTC")

    first_day = windowed(tmp_path)
    first_day.gap("x", "invalid_artifact:unreadable", time_range=("2026-08-01", "2026-08-01"))
    assert first_day.finish().complete_coverage_frontier is None

    # A Gap that names no period falls before every period.
    unplaced = windowed(tmp_path)
    unplaced.gap("_manifest.json", "invalid_capture_manifest:KeyError")
    assert unplaced.finish().complete_coverage_frontier is None

    # Without a declared window, or without any capture read, there is no completeness claim.
    assert recorder().finish().complete_coverage_frontier is None
    unread = recorder()
    unread.window({day.isoformat(): end_of_day(day, "UTC") for day in DAYS})
    assert unread.finish().complete_coverage_frontier is None


def test_frontier_never_passes_the_earliest_capture(tmp_path: Path) -> None:
    # Downloaded at noon on the second day: articles published that afternoon are not in it.
    noon = datetime(2026, 8, 2, 12, tzinfo=UTC)
    assert windowed(tmp_path, captured_at=noon).finish().complete_coverage_frontier == noon
    # A Gap earlier than the capture still decides.
    early_gap = windowed(tmp_path, captured_at=noon)
    early_gap.gap("x", "expected_artifact_missing", time_range=("2026-08-02", "2026-08-02"))
    assert early_gap.finish().complete_coverage_frontier == end_of_day(DAYS[0], "UTC")


def test_a_conflict_holds_the_frontier_before_its_earliest_copy(tmp_path: Path) -> None:
    run = windowed(tmp_path)
    articles = run.native_copies()
    for name, day in (("a", "2026-08-01"), ("x", "2026-08-01"), ("b", "2026-08-02"),
                      ("x", "2026-08-03"), ("c", "2026-08-03")):
        articles.add(name, "changed" if (name, day) == ("x", "2026-08-03") else "same", name,
                     time_range=(day, day))
    result = run.finish()
    assert articles.kept() == ["a", "b", "c"]
    # The Gap carries the first copy's day; day 1 lost its x, so nothing is complete.
    assert [gap.time_range for gap in result.gaps] == [("2026-08-01", "2026-08-01")]
    assert result.complete_coverage_frontier is None

    # The same holds when the copies are read latest first.
    reversed_run = windowed(tmp_path)
    copies = reversed_run.native_copies()
    copies.add("x", "changed", "x", time_range=("2026-08-03", "2026-08-03"))
    copies.add("x", "same", "x", time_range=("2026-08-02", "2026-08-02"))
    copies.add("x", "same", "x", time_range=("2026-08-01", "2026-08-01"))   # a later copy of x
    assert reversed_run.finish().complete_coverage_frontier is None


def test_a_gap_in_an_undeclared_period_is_an_error(tmp_path: Path) -> None:
    run = windowed(tmp_path)
    with pytest.raises(ValueError, match="does not declare"):
        run.gap("x", "expected_artifact_missing", time_range=("2026-07-31", "2026-07-31"))
    with pytest.raises(ValueError, match="does not declare"):
        run.gap("x", "missing_kline_interval", period="2026-08-04")
    # A Gap recorded before the window is checked when the window is declared.
    early = recorder()
    early.gap("x", "expected_artifact_missing", time_range=("2026-09-01", "2026-09-01"))
    with pytest.raises(ValueError, match="does not declare"):
        early.window({day.isoformat(): end_of_day(day, "UTC") for day in DAYS})


def test_window_periods_must_ascend() -> None:
    with pytest.raises(ValueError, match="ascending"):
        recorder().window({"2026-08-02": end_of_day(DAYS[1], "UTC"), "2026-08-01": end_of_day(DAYS[0], "UTC")})


def test_each_raw_capture_is_listed_once_with_its_checksum(tmp_path: Path) -> None:
    record_capture(tmp_path, "page.json", "https://example.test/page", b"{}", captured_at=CAPTURED,
                   content_type="application/json")
    run = recorder(tmp_path)
    artifact = run.load("page.json")
    run.load("page.json")
    (entry,) = run.finish().raw_captures
    assert (entry.locator, entry.sha256, entry.size, entry.captured_at, entry.url, entry.content_type) == (
        "page.json", artifact.sha256, 2, CAPTURED, "https://example.test/page", "application/json")

    # The same locator with other bytes within one run is an error, never a silent second entry.
    other = recorder(tmp_path)
    other.capture(artifact)
    changed = load_capture(tmp_path, "page.json")
    with pytest.raises(ValueError, match="changed during the run"):
        other.capture(type(changed)(changed.path, changed.locator, changed.url, changed.requested_url,
                                    changed.captured_at, changed.content_type, "f" * 64, changed.size))


def test_one_record_id_with_two_contents_is_an_adapter_error() -> None:
    run = recorder()
    run.record(record("a", CAPTURED))
    run.record(record("a", CAPTURED))               # the same Record again collapses
    with pytest.raises(ValueError, match="share record_id"):
        run.record(record("a", CAPTURED, title="other"))
    assert run.finish().duplicate_copies == 1


@pytest.mark.parametrize("extras", [
    {"days": ("2026-08-01",)}, {"when": CAPTURED}, {"ratio": float("nan")}, {"ids": {1: "a"}},
])
def test_extras_must_be_plain_json(extras: dict) -> None:
    with pytest.raises((TypeError, ValueError)):
        recorder().finish(extras=extras)


def test_finish_derives_the_manifest_and_runs_once() -> None:
    run = recorder(expected_records=3, discovery_cursor="2026-08-03")
    run.record(record("b", datetime(2026, 8, 2, tzinfo=UTC), license_tag="cc-by"))
    run.record(record("a", datetime(2026, 8, 1, tzinfo=UTC)))
    run.raw_only_row("row=7", "invalid_kline:bad close")
    run.raw_only_row("row=8", "invalid_kline:bad open")
    result = run.finish(extras={"rule_version": "demo-v1"})
    manifest = result.manifest
    assert (manifest.adapter_version, manifest.discovery_cursor, manifest.extras) == (
        "demo-feed-v1", "2026-08-03", {"rule_version": "demo-v1"})
    assert (manifest.first_available_at, manifest.last_available_at) == (
        datetime(2026, 8, 1, tzinfo=UTC), datetime(2026, 8, 2, tzinfo=UTC))
    assert manifest.license_tags == ("cc-by", "public")
    assert manifest.counts.gaps_by_reason == {"invalid_kline": 2}
    assert (manifest.counts.expected_records, manifest.counts.emitted_records,
            manifest.counts.raw_only_rows) == (3, 2, 2)
    with pytest.raises(RuntimeError, match="already called"):
        run.finish()
