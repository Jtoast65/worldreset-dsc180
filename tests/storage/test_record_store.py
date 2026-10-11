import json
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from worldreset.core.models import AdapterRun, AvailabilityEvidence, Gap, RawCaptureEntry, Record
from worldreset.storage.record_store import PublishedHeadMoved, RecordStore

CAPTURE = datetime(2026, 9, 29, 13, 46, 24, tzinfo=UTC)
RAW = RawCaptureEntry("raw/sample.json", "0" * 64, 2, CAPTURE, "https://example.test/sample.json")


def record(identifier, available_at, *, native_order=None, logical_key=None, title=None):
    return Record(
        identifier, "forecast-news", "news", logical_key or identifier, identifier,
        native_order, available_at,
        AvailabilityEvidence("exact", "exact_payload_capture", "capture-manifest"),
        "text", {"title": title or identifier}, {"raw_capture": "fixture"}, "public",
    )


def run(identifier, *records):
    return AdapterRun(
        identifier, "forecast-news", {"bounded": True}, tuple(records),
        gaps=(Gap("forecast-news", "sample", "historical zone unknown"),),
        adapter_version="fixture-v1", raw_captures=(RAW,),
    )


def test_future_append_and_backfill_preserve_pinned_view(tmp_path):
    store = RecordStore(tmp_path)
    first = store.stage(run("first", record("a", CAPTURE)))
    env1 = store.publish({"forecast-news": first})
    as_of = CAPTURE
    before = store.browse(source_id="forecast-news", as_of=as_of, environment_version=env1.environment_version)
    assert [row.record_id for row in before.records] == ["a"]
    assert store.browse(source_id="forecast-news", as_of=CAPTURE - timedelta(microseconds=1)).total == 0
    assert store.get(record_id="a", as_of=CAPTURE - timedelta(microseconds=1)) is None
    assert store.get(record_id="missing", as_of=CAPTURE - timedelta(microseconds=1)) is None

    future = store.stage(run("future", record("b", CAPTURE + timedelta(days=1))), base_source_version=first)
    # Staging alone never changes the published head.
    assert store.resolve().environment_version == env1.environment_version
    env2 = store.publish({"forecast-news": future})
    after_future = store.browse(source_id="forecast-news", as_of=as_of)
    assert [row.record_id for row in after_future.records] == ["a"]
    assert after_future.visible_view_id == before.visible_view_id

    backfill = store.stage(run("backfill", record("c", CAPTURE - timedelta(hours=1))), base_source_version=future)
    store.publish({"forecast-news": backfill})
    assert store.browse(source_id="forecast-news", as_of=as_of).total == 2
    pinned = store.browse(source_id="forecast-news", as_of=as_of, environment_version=env2.environment_version)
    assert [row.record_id for row in pinned.records] == ["a"]


def test_pagination_uses_explicit_environment_pin(tmp_path):
    store = RecordStore(tmp_path)
    first = store.stage(run("first", record("a", CAPTURE), record("b", CAPTURE)))
    env = store.publish({"forecast-news": first})
    page1 = store.browse(source_id="forecast-news", as_of=CAPTURE, limit=1)
    assert page1.next_offset == 1
    added = store.stage(run("added", record("c", CAPTURE)), base_source_version=first)
    store.publish({"forecast-news": added})
    page2 = store.browse(
        source_id="forecast-news", as_of=CAPTURE, limit=1,
        offset=page1.next_offset, environment_version=env.environment_version,
    )
    assert [row.record_id for row in page2.records] == ["b"]
    assert page2.visible_view_id == page1.visible_view_id


def test_same_id_conflict_requires_explicit_rebuild_and_run_receipt_persists(tmp_path):
    store = RecordStore(tmp_path)
    first = store.stage(run("first", record("a", CAPTURE)))
    with pytest.raises(ValueError, match="rebuild"):
        store.stage(run("changed", record("a", CAPTURE, title="corrected")), base_source_version=first)
    rebuild = run("rebuild", record("a", CAPTURE, title="corrected"))
    rebuilt = store.stage(rebuild)
    assert rebuilt.version_id != first.version_id
    # The refused run left no Adapter-run Manifest behind.
    assert len(list((tmp_path / "runs" / "forecast-news").glob("*.json"))) == 2
    # The store gives back exactly the Manifest the run declared, plus what staging did.
    staged = store.staged_run(rebuilt)
    assert staged.manifest == rebuild.manifest
    assert staged.manifest.raw_captures == (RAW,)
    assert [gap.reason for gap in staged.manifest.gaps] == ["historical zone unknown"]
    assert (staged.record_ids, staged.base_source_version, staged.source_version) == (
        ("a",), None, rebuilt.version_id)
    assert store.staged_run(first).manifest.run_id == "first"


def test_adapter_run_manifest_from_before_the_typed_layout_is_refused(tmp_path):
    store = RecordStore(tmp_path)
    ref = store.stage(run("first", record("a", CAPTURE)))
    # The shape written before the typed Adapter-run Manifest: hand-made raw_captures and a free-form metadata dict.
    (tmp_path / "runs" / "forecast-news" / f"{ref.version_id}.json").write_text(json.dumps({
        "run_id": "first", "source_id": "forecast-news", "selection": {}, "record_ids": ["a"],
        "gaps": [], "raw_captures": [], "metadata": {}, "base_source_version": None,
        "result_source_version": ref.version_id, "segments_written": ["2026-09"]}))
    with pytest.raises(ValueError, match="predates the typed layout"):
        store.staged_run(ref)


def test_trusted_provenance_change_does_not_change_visible_view_id(tmp_path):
    store = RecordStore(tmp_path)
    original = record("a", CAPTURE)
    first = store.stage(run("first", original))
    store.publish({"forecast-news": first})
    prior_id = store.browse(source_id="forecast-news", as_of=CAPTURE).visible_view_id
    # Rebuild is explicit because the same public Record ID has revised internal metadata.
    revised = replace(original, provenance={"raw_capture": "reverified"})
    second = store.stage(run("rebuild", revised))
    store.publish({"forecast-news": second})
    assert store.browse(source_id="forecast-news", as_of=CAPTURE).visible_view_id == prior_id


def test_whole_table_environment_from_before_month_segments_is_refused(tmp_path):
    store = RecordStore(tmp_path)
    store.publish({"forecast-news": store.stage(run("first", record("a", CAPTURE)))})
    # The Environment Manifest shape written before month segments: one Lance table per Source version.
    (tmp_path / "environments" / "whole-table.json").write_text(json.dumps({
        "environment_version": "whole-table", "created_at": CAPTURE.isoformat(),
        "sources": {"forecast-news": {
            "source_id": "forecast-news", "version_id": "old", "adapter_run_id": "first",
            "dataset_path": "sources/forecast-news/old.lance", "lance_version": 1}},
    }))
    with pytest.raises(ValueError, match="whole-table layout"):
        store.browse(source_id="forecast-news", as_of=CAPTURE, environment_version="whole-table")
    assert store.browse(source_id="forecast-news", as_of=CAPTURE).total == 1


def test_latest_visible_applies_time_gate_before_native_revision_order(tmp_path):
    store = RecordStore(tmp_path)
    first = store.stage(run(
        "first",
        record("rev1", CAPTURE, native_order=1, logical_key="story"),
        record("rev2", CAPTURE + timedelta(days=1), native_order=2, logical_key="story"),
    ))
    store.publish({"forecast-news": first})
    assert store.latest_visible(source_id="forecast-news", logical_key="story", as_of=CAPTURE).record_id == "rev1"
    assert store.latest_visible(source_id="forecast-news", logical_key="story", as_of=CAPTURE + timedelta(days=1)).record_id == "rev2"


def test_latest_visible_rejects_unordered_or_mixed_native_order(tmp_path):
    store = RecordStore(tmp_path)
    first = store.stage(run("first", record("a", CAPTURE, logical_key="story")))
    store.publish({"forecast-news": first})
    with pytest.raises(ValueError, match="native revision order"):
        store.latest_visible(source_id="forecast-news", logical_key="story", as_of=CAPTURE)


def test_latest_visible_rejects_ambiguous_equal_native_revision(tmp_path):
    store = RecordStore(tmp_path)
    first = store.stage(run(
        "first",
        record("a", CAPTURE, native_order=1, logical_key="story"),
        record("b", CAPTURE, native_order=1, logical_key="story"),
    ))
    store.publish({"forecast-news": first})
    with pytest.raises(ValueError, match="ambiguous"):
        store.latest_visible(source_id="forecast-news", logical_key="story", as_of=CAPTURE)


def test_latest_visible_rejects_mixed_native_order_types(tmp_path):
    store = RecordStore(tmp_path)
    first = store.stage(run(
        "first",
        record("a", CAPTURE, native_order=1, logical_key="story"),
        record("b", CAPTURE, native_order="2", logical_key="story"),
    ))
    store.publish({"forecast-news": first})
    with pytest.raises(ValueError, match="comparable"):
        store.latest_visible(source_id="forecast-news", logical_key="story", as_of=CAPTURE)


def test_failing_prepare_publishes_nothing(tmp_path):
    def boom(manifest):
        raise RuntimeError("index build failed")

    store = RecordStore(tmp_path)
    first = store.stage(run("first", record("a", CAPTURE)))
    with pytest.raises(RuntimeError, match="index build failed"):
        store.publish({"forecast-news": first}, prepare=boom)
    head = tmp_path / "published-head.json"
    assert not head.exists()                                    # a fresh store stays unpublished

    store.publish({"forecast-news": first})
    before, files = head.read_bytes(), sorted((tmp_path / "environments").rglob("*"))
    second = store.stage(run("second", record("b", CAPTURE)), base_source_version=first)
    with pytest.raises(RuntimeError, match="index build failed"):
        store.publish({"forecast-news": second}, prepare=boom)
    assert head.read_bytes() == before                          # the old head is byte-identical
    assert sorted((tmp_path / "environments").rglob("*")) == files   # no new Environment file


def test_head_names_the_published_environment_or_none(tmp_path):
    store = RecordStore(tmp_path)
    assert store.head() is None
    with pytest.raises(FileNotFoundError):
        store.resolve()
    env = store.publish({"forecast-news": store.stage(run("first", record("a", CAPTURE)))})
    assert store.head() == env.environment_version == store.resolve().environment_version
    (tmp_path / "published-head.json").write_text("{")
    with pytest.raises(ValueError):                            # unreadable is not "no head"
        store.head()


def test_publish_refuses_a_head_that_moved_since_it_was_read(tmp_path):
    prepared = []
    store = RecordStore(tmp_path)
    first = store.stage(run("first", record("a", CAPTURE)))
    with pytest.raises(PublishedHeadMoved, match="it is unset"):  # a head was expected; there is none
        store.publish({"forecast-news": first}, expected_head="0" * 32)
    assert store.head() is None
    env1 = store.publish({"forecast-news": first}, expected_head=None)
    second = store.stage(run("second", record("b", CAPTURE)), base_source_version=first)
    env2 = store.publish({"forecast-news": second}, expected_head=env1.environment_version)
    head, files = (tmp_path / "published-head.json").read_bytes(), sorted((tmp_path / "environments").iterdir())

    third = store.stage(run("third", record("c", CAPTURE)), base_source_version=first)
    for stale in (None, env1.environment_version):
        with pytest.raises(PublishedHeadMoved, match="moved") as refused:
            store.publish({"forecast-news": third}, prepare=prepared.append, expected_head=stale)
        assert (refused.value.expected, refused.value.current) == (stale, env2.environment_version)
    assert prepared == []                                        # refused before building indexes
    assert (tmp_path / "published-head.json").read_bytes() == head
    assert sorted((tmp_path / "environments").iterdir()) == files    # no Environment Manifest written
    assert [r.record_id for r in store.browse(source_id="forecast-news", as_of=CAPTURE).records] == ["a", "b"]


def test_publications_computed_from_one_head_land_one_at_a_time(tmp_path):
    """Four publishers read the same head and build their indexes at the same time, so all pass
    the first check. The second check, under the lock, lets exactly one of them move the head."""
    store = RecordStore(tmp_path)
    base = store.stage(run("base", record("a", CAPTURE)))
    start = store.publish({"forecast-news": base}).environment_version
    refs = [store.stage(run(f"run{i}", record(f"x{i}", CAPTURE)), base_source_version=base) for i in range(4)]
    together = threading.Barrier(len(refs))
    outcomes: list[object] = [None] * len(refs)

    def publisher(i: int) -> None:
        try:
            # Its own RecordStore, as another process would have.
            outcomes[i] = RecordStore(tmp_path).publish(
                {"forecast-news": refs[i]}, prepare=lambda manifest: together.wait(timeout=30),
                expected_head=start).environment_version
        except PublishedHeadMoved as error:
            outcomes[i] = error

    threads = [threading.Thread(target=publisher, args=(i,)) for i in range(len(refs))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    landed = [outcome for outcome in outcomes if isinstance(outcome, str)]
    assert len(landed) == 1
    assert all(isinstance(outcome, PublishedHeadMoved) for outcome in outcomes if outcome not in landed)
    assert store.head() == landed[0]
    assert len(list((tmp_path / "environments").iterdir())) == 2      # the start and the one that landed

