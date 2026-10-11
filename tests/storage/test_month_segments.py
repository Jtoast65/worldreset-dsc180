"""Month segments: what staging writes, what it keeps, and what older Environments still read.

A Source version is a set of month segments. Adding a later month and adding an
earlier month each add one segment; changing a month writes a new version of that segment
only. Every other segment keeps its dataset path, digest and files, and an older Environment
version keeps reading exactly its own segments.
"""

from __future__ import annotations

import json
import random
from datetime import UTC, datetime, timedelta

import lance
import pytest

from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research import lexical_index as lx
from worldreset.research.models import DateContext, SearchRequest
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore, month_of

SOURCE = "forecast-news"
WIKI = "fixture-wiki-revisions"          # revisions whose versions supersede (tests/fixture_sources)
MAY, JULY, AUGUST, SEPTEMBER, OCTOBER = (datetime(2026, month, 10, 12, tzinfo=UTC) for month in (5, 7, 8, 9, 10))
FAR = datetime(2030, 1, 1, tzinfo=UTC)
TICK = timedelta(microseconds=1)


def record(identifier, when, *, title=None, logical_key=None, native_order=None, source=SOURCE):
    return Record(identifier, source, "fixture", logical_key or identifier, identifier, native_order, when,
                  AvailabilityEvidence("exact", "source_declared_time", "fixture"),
                  "text", {"title": title or identifier}, {"fixture": True}, "fixture")


def run(identifier, *records):
    return AdapterRun(identifier, SOURCE, {}, tuple(records))


def segments(store, ref):
    return {segment.month: segment for segment in store.source_version(ref).segments}


def files(store, months):
    """Every file of each month's segment dataset, with its size, inode and modification time."""
    snapshot = {}
    for month, segment in months.items():
        root = store.root / segment.dataset_path
        for path in sorted(root.rglob("*")):
            if path.is_file():
                stat = path.stat()
                snapshot[(month, str(path.relative_to(root)))] = (stat.st_size, stat.st_ino, stat.st_mtime_ns)
    return snapshot


def datasets(store):
    """Every segment dataset on disk, as a path relative to the store root."""
    return {str(path.relative_to(store.root)) for path in store.root.glob("sources/*/segments/*/*.lance")}


def written(store, ref):
    """The months whose dataset the run behind ``ref`` created (its Adapter-run Manifest)."""
    return list(store.staged_run(ref).segments_written)


def visible_ids(store, environment, as_of=FAR):
    page = store.browse(source_id=SOURCE, as_of=as_of, limit=1000, environment_version=environment)
    return [item.record_id for item in page.records]


def test_stage_writes_one_dataset_per_utc_month_in_local_ordinal_order(tmp_path):
    store = RecordStore(tmp_path)
    boundary = datetime(2026, 8, 1, tzinfo=UTC)
    ref = store.stage(run("first", record("b", JULY), record("a", JULY), record("last-of-july", boundary - TICK),
                          record("first-of-august", boundary), record("october", OCTOBER)))
    version = store.source_version(ref)
    july, august, october = version.segments
    assert [july.month, august.month, october.month] == ["2026-07", "2026-08", "2026-10"]
    assert version.absent_months == ("2026-09",)
    assert month_of(boundary - TICK) == "2026-07" and month_of(boundary) == "2026-08"
    assert (july.record_count, july.first_available_at, july.last_available_at) == (3, JULY, boundary - TICK)
    assert july.identity == (SOURCE, "2026-07", july.digest)
    assert july.dataset_path == f"sources/{SOURCE}/segments/2026-07/{july.digest}.lance"
    # Row i of a segment's dataset is local ordinal i: sorted by (available_at, record_id).
    rows = lance.dataset(str(tmp_path / july.dataset_path)).to_table(columns=["record_id"]).column("record_id")
    assert rows.to_pylist() == ["a", "b", "last-of-july"]
    assert [item.record_id for item in store.segment_records(july)] == ["a", "b", "last-of-july"]
    # The Source-version Manifest on disk lists the same segments and the absent month.
    manifest = json.loads((tmp_path / ref.manifest_path).read_text())
    assert [item["digest"] for item in manifest["segments"]] == [july.digest, august.digest, october.digest]
    assert (manifest["record_count"], manifest["absent_months"]) == (5, ["2026-09"])
    assert written(store, ref) == ["2026-07", "2026-08", "2026-10"]


def test_a_segment_is_read_by_local_ordinal_through_the_time_gate(tmp_path):
    """What a per-segment index needs: Records at its ordinals, and the version columns."""
    store = RecordStore(tmp_path)
    july = [record(f"j{i}", JULY + timedelta(hours=i), logical_key="story", native_order=i if i % 2 else f"v{i}")
            for i in range(4)]
    ref = store.stage(run("first", *reversed(july), record("aug", AUGUST)))
    segment = store.source_version(ref).segments[0]
    rows = store.segment_records(segment)
    assert store.segment_records_at(segment, [3, 0, 3], as_of=FAR) == [rows[3], rows[0], rows[3]]
    early = JULY + timedelta(hours=1)
    assert store.segment_records_at(segment, [1], as_of=early) == [rows[1]]
    with pytest.raises(ValueError, match="not visible"):
        store.segment_records_at(segment, [2], as_of=early)       # later than the As-of time
    assert store.segment_versions(segment) == [("story", "v0", JULY), ("story", 1, JULY + timedelta(hours=1)),
                                               ("story", "v2", JULY + timedelta(hours=2)),
                                               ("story", 3, JULY + timedelta(hours=3))]


def test_a_source_version_manifest_of_another_layout_is_refused(tmp_path):
    ref = RecordStore(tmp_path).stage(run("first", record("jul", JULY)))
    path = tmp_path / ref.manifest_path
    path.write_text(path.read_text().replace('"month-segments-v1"', '"month-segments-v2"'))
    with pytest.raises(ValueError, match="layout"):
        RecordStore(tmp_path).source_version(ref)


def test_adding_a_later_month_writes_only_that_segment(tmp_path):
    store = RecordStore(tmp_path)
    base = store.stage(run("base", record("jul", JULY), record("aug", AUGUST)))
    old = store.publish({SOURCE: base}).environment_version
    kept, before, on_disk = segments(store, base), files(store, segments(store, base)), datasets(store)

    later = store.stage(run("later", record("sep", SEPTEMBER)), base_source_version=base)
    store.publish({SOURCE: later})
    after = segments(store, later)
    assert {month: after[month] for month in kept} == kept     # same path, digest and Lance version
    assert files(store, kept) == before
    assert datasets(store) == on_disk | {after["2026-09"].dataset_path}
    assert written(store, later) == ["2026-09"]
    assert visible_ids(store, None) == ["jul", "aug", "sep"]
    assert visible_ids(store, old) == ["jul", "aug"] and segments(store, store.resolve(old).sources[SOURCE]) == kept


def test_adding_an_earlier_month_writes_only_that_segment(tmp_path):
    store = RecordStore(tmp_path)
    base = store.stage(run("base", record("aug", AUGUST), record("sep", SEPTEMBER)))
    old = store.publish({SOURCE: base}).environment_version
    kept, before, on_disk = segments(store, base), files(store, segments(store, base)), datasets(store)

    earlier = store.stage(run("earlier", record("may", MAY)), base_source_version=base)
    store.publish({SOURCE: earlier})
    after = segments(store, earlier)
    assert {month: after[month] for month in kept} == kept
    assert files(store, kept) == before
    assert datasets(store) == on_disk | {after["2026-05"].dataset_path}
    assert store.source_version(earlier).absent_months == ("2026-06", "2026-07")
    assert written(store, earlier) == ["2026-05"]
    assert visible_ids(store, None) == ["may", "aug", "sep"]
    assert visible_ids(store, old) == ["aug", "sep"] and segments(store, store.resolve(old).sources[SOURCE]) == kept


def test_changing_a_month_writes_a_new_version_of_only_that_segment(tmp_path):
    store = RecordStore(tmp_path)
    base = store.stage(run("base", record("jul", JULY), record("aug", AUGUST), record("sep", SEPTEMBER)))
    old = store.publish({SOURCE: base}).environment_version
    kept, before, on_disk = segments(store, base), files(store, segments(store, base)), datasets(store)
    july_end = datetime(2026, 8, 1, tzinfo=UTC) - TICK
    july_view = store.browse(source_id=SOURCE, as_of=july_end).visible_view_id

    backfill = store.stage(run("backfill", record("aug-late-find", AUGUST - timedelta(days=3))),
                           base_source_version=base)
    store.publish({SOURCE: backfill})
    after = segments(store, backfill)
    assert after["2026-08"].digest != kept["2026-08"].digest
    assert after["2026-08"].dataset_path != kept["2026-08"].dataset_path
    assert (after["2026-07"], after["2026-09"]) == (kept["2026-07"], kept["2026-09"])
    # The old August dataset is still there, untouched, next to its new version.
    assert files(store, kept) == before
    assert datasets(store) == on_disk | {after["2026-08"].dataset_path}
    assert written(store, backfill) == ["2026-08"]
    assert visible_ids(store, None) == ["jul", "aug-late-find", "aug", "sep"]
    assert visible_ids(store, old) == ["jul", "aug", "sep"] and segments(store, store.resolve(old).sources[SOURCE]) == kept
    # A change in August does not change what an As-of time in July sees.
    assert store.browse(source_id=SOURCE, as_of=july_end).visible_view_id == july_view


def test_a_run_into_an_existing_month_keeps_unchanged_records_and_segments(tmp_path):
    store = RecordStore(tmp_path)
    base = store.stage(run("base", record("jul", JULY), record("aug", AUGUST)))
    kept = segments(store, base)
    # "jul" and "aug" are repeated unchanged; "aug-2" lands in the existing August.
    mixed = store.stage(run("mixed", record("jul", JULY), record("aug", AUGUST), record("aug-2", AUGUST + TICK)),
                        base_source_version=base)
    after = segments(store, mixed)
    assert after["2026-07"] == kept["2026-07"]          # touched with identical content: kept
    assert [item.record_id for item in store.segment_records(after["2026-08"])] == ["aug", "aug-2"]
    assert written(store, mixed) == ["2026-08"]
    repeat = store.stage(run("repeat", record("aug-2", AUGUST + TICK)), base_source_version=mixed)
    assert segments(store, repeat) == after and written(store, repeat) == []


def test_a_changed_record_needs_a_rebuild_even_when_it_moves_month(tmp_path):
    store = RecordStore(tmp_path)
    base = store.stage(run("base", record("a", JULY), record("b", SEPTEMBER)))
    on_disk, versions = datasets(store), set((tmp_path / "sources" / SOURCE / "versions").iterdir())
    # A corrected Available-at moves "a" to August, a month the base does not have.
    with pytest.raises(ValueError, match="rebuild"):
        store.stage(run("moved", record("a", AUGUST)), base_source_version=base)
    # The same, while the run also touches July (the base month that holds "a").
    with pytest.raises(ValueError, match="rebuild"):
        store.stage(run("moved", record("a", AUGUST), record("c", JULY)), base_source_version=base)
    with pytest.raises(ValueError, match="rebuild"):
        store.stage(run("twice", record("c", AUGUST), record("c", AUGUST, title="other")), base_source_version=base)
    assert datasets(store) == on_disk                      # nothing is written before every check passes
    assert set((tmp_path / "sources" / SOURCE / "versions").iterdir()) == versions


def test_a_rebuild_without_a_base_rewrites_only_months_whose_content_changed(tmp_path):
    store = RecordStore(tmp_path)
    first = store.stage(run("first", record("jul", JULY), record("aug", AUGUST), record("sep", SEPTEMBER)))
    kept, before = segments(store, first), files(store, segments(store, first))
    rebuilt = store.stage(run("rebuild", record("jul", JULY), record("aug", AUGUST, title="corrected"),
                              record("sep", SEPTEMBER)))
    after = segments(store, rebuilt)
    assert (after["2026-07"], after["2026-09"]) == (kept["2026-07"], kept["2026-09"])
    assert after["2026-08"].digest != kept["2026-08"].digest
    assert files(store, kept) == before
    assert written(store, rebuilt) == ["2026-08"]


def test_a_source_spanning_many_months_grows_one_segment_per_run(tmp_path):
    """Forty months over four years, staged one month per run in shuffled order (forward and
    backward), equal the same Records staged at once: same segments, nothing rewritten."""
    def month_start(i):                                  # i months after November 2023
        return datetime(2023 + (10 + i) // 12, (10 + i) % 12 + 1, 1, tzinfo=UTC)

    empty = {3, 10, 17, 24, 31, 38, 45}                  # months without Records
    times = [month_start(i) + timedelta(days=14) for i in range(47) if i not in empty]
    story = [record(f"m{n:02d}", when, logical_key="story", native_order=n) for n, when in enumerate(times)]
    store = RecordStore(tmp_path)
    order = list(range(len(story)))
    random.Random(3).shuffle(order)
    ref, environments = None, []
    for step, position in enumerate(order):
        before = datasets(store)
        kept = segments(store, ref) if ref else {}
        ref = store.stage(run(f"month-{step}", story[position]), base_source_version=ref)
        environments.append(store.publish({SOURCE: ref}).environment_version)
        after = segments(store, ref)
        assert {month: after[month] for month in kept} == kept
        assert datasets(store) == before | {after[month_of(story[position].available_at)].dataset_path}
    version = store.source_version(ref)
    assert len(version.segments) == len(story) == 40
    assert version.absent_months == tuple(month_of(month_start(i)) for i in sorted(empty))
    on_disk = datasets(store)
    at_once = store.stage(AdapterRun("at-once", SOURCE, {}, tuple(story)))
    assert store.source_version(at_once).segments == version.segments and datasets(store) == on_disk
    assert written(store, at_once) == []
    # Reads and the latest version cross every month; the first Environment still sees one month.
    assert visible_ids(store, None) == [item.record_id for item in story]
    for i in (0, 17, 39):
        as_of = story[i].available_at
        assert store.latest_visible(source_id=SOURCE, logical_key="story", as_of=as_of).record_id == f"m{i:02d}"
    assert visible_ids(store, environments[0]) == [story[order[0]].record_id]


def test_supersession_is_recomputed_per_source_version_across_segments(tmp_path):
    def revision(number, when):
        return Record(f"{WIKI}:p1:r{number}", WIKI, "fixture", "p1", f"r{number}", number, when,
                      AvailabilityEvidence("exact", "source_declared_time", "fixture"), "document",
                      {"page_id": 1, "revision_id": number, "parent_id": number - 1 or None,
                       "title": "Parsing dates", "wikitext": f"Revision {number}."}, {"fixture": True}, "fixture")

    store = RecordStore(tmp_path)
    first = store.stage(AdapterRun("r1", WIKI, {}, (revision(1, JULY),)))
    old = store.publish({WIKI: first}).environment_version
    second = store.stage(AdapterRun("r2", WIKI, {}, (revision(2, SEPTEMBER),)), base_source_version=first)
    store.publish({WIKI: second})
    service = ResearchService(store)

    def latest(as_of):
        response = service.search(SearchRequest(context=DateContext(as_of=as_of), source=WIKI))
        return [item["id"] for item in response["results"]]

    assert latest(AUGUST) == [f"{WIKI}:p1:r1"]
    assert latest(OCTOBER) == [f"{WIKI}:p1:r2"]
    # r1 (July segment) is superseded when r2 (September segment) becomes visible.
    assert service.indexes.groups(second).versions("p1") == [
        ("2026-07", 0, lx.micros(JULY), lx.micros(SEPTEMBER)), ("2026-09", 0, lx.micros(SEPTEMBER), lx.NEVER)]
    # The older Source version holds r1 alone: nothing relates it to another version.
    assert service.indexes.groups(store.resolve(old).sources[WIKI]).versions("p1") is None
