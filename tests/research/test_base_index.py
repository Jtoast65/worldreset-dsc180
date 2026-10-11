"""The base index per month segment: what publication builds, what a search loads and reads.

One index per segment, keyed by its identity and shared by Source versions; one version-groups
file per set of segments. A search loads only segments with a visible Record and reads each
result from its own segment by local ordinal.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research import base_index
from worldreset.research import lexical_index as lx
from worldreset.research.models import DateContext, ReadRequest, SearchRequest
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore, month_of

SOURCE = "fixture-wiki-revisions"          # a fixture Source (tests/fixture_sources)
START = datetime(2025, 1, 1, tzinfo=UTC)
WORDS = ["storm", "rate", "filing", "wheat", "price", "survey", "court", "election"]


def revisions(count: int, start: datetime, days: int, prefix: str, seed: int = 5) -> list[Record]:
    """Page revisions spread over months; one page's revisions often fall in different months."""
    rng = random.Random(seed)
    return [Record(f"{SOURCE}:{prefix}{i}", SOURCE, "fixture", f"page{rng.randrange(count // 4)}", f"{prefix}{i}",
                   rng.randrange(1, 9), start + timedelta(seconds=rng.randrange(days * 86_400)),
                   AvailabilityEvidence("exact", "source_declared_time", "fixture"), "wikitext_revision",
                   {"page_id": i % 3, "revision_id": i, "wikitext": " ".join(rng.choices(WORDS, k=rng.randint(4, 30)))},
                   {"fixture": True}, "fixture")
            for i in range(count)]


def published(tmp_path, records: list[Record]):
    store = RecordStore(tmp_path)
    ref = store.stage(AdapterRun("base", SOURCE, {}, tuple(records)))
    store.publish({SOURCE: ref})
    return store, ref


def test_the_visible_digest_is_one_chain_over_the_visible_prefix(tmp_path):
    """Chained over segments, the running digest equals one chain over every visible Record in
    (available_at, record_id) order: the value one unsegmented index gave."""
    records = revisions(120, START, 120, "r")
    store, ref = published(tmp_path, records)
    indexes = base_index.BaseIndexes(store)
    ordered = sorted(records, key=lambda record: (record.available_at, record.record_id))
    for as_of in (START + timedelta(days=10), datetime(2025, 3, 1, tzinfo=UTC) - timedelta(microseconds=1),
                  datetime(2025, 3, 1, tzinfo=UTC), START + timedelta(days=75, hours=7), START + timedelta(days=200)):
        prefix = indexes.visible(ref, lx.micros(as_of))
        visible = [lx.view_digest(record) for record in ordered if record.available_at <= as_of]
        assert prefix.count == len(visible)
        assert prefix.digest() == (lx._running("", visible)[-1] if visible else "")


def test_a_search_loads_only_the_segments_its_as_of_time_can_see(tmp_path, monkeypatch):
    store, ref = published(tmp_path, revisions(120, START, 120, "r"))
    base_index.persist_environment(store, store.resolve())
    loaded: list[str] = []
    original = lx.load
    monkeypatch.setattr(lx, "load", lambda root, identity: loaded.append(identity[1]) or original(root, identity))
    as_of = datetime(2025, 2, 10, tzinfo=UTC)
    service = ResearchService(store)
    response = service.search(SearchRequest(context=DateContext(as_of=as_of), query="storm", source=SOURCE))
    assert response["total"] > 0
    assert loaded == ["2025-01", "2025-02"]                  # March and April are never opened
    months = [segment.month for segment in store.source_version(ref).segments]
    assert months == ["2025-01", "2025-02", "2025-03", "2025-04"]
    assert response["receipt"]["indexes"][SOURCE] == [
        f"{segment.month}:{segment.digest}" for segment in store.source_version(ref).segments[:2]]


def test_reads_and_result_pages_go_to_the_records_own_segment(tmp_path, monkeypatch):
    records = revisions(80, START, 90, "r")
    store, _ = published(tmp_path, records)
    as_of = START + timedelta(days=100)

    def no_scan(*args, **kwargs):
        raise AssertionError("scanned segments for an id the index already places")

    monkeypatch.setattr(store, "get", no_scan)
    monkeypatch.setattr(store, "visible_by_ids", no_scan)
    reads: list[tuple[str, list[int]]] = []
    original = store.segment_records_at
    monkeypatch.setattr(store, "segment_records_at", lambda segment, ordinals, *, as_of: reads.append(
        (segment.month, list(ordinals))) or original(segment, ordinals, as_of=as_of))
    service = ResearchService(store)
    page = service.search(SearchRequest(context=DateContext(as_of=as_of), source=SOURCE, versions="all", limit=50))
    by_id = {record.record_id: record for record in records}
    assert {month for month, _ in reads} == {month_of(by_id[item["id"]].available_at) for item in page["results"]}
    assert sum(len(ordinals) for _, ordinals in reads) == len(page["results"]) == 50
    reads.clear()
    target = by_id[page["results"][-1]["id"]]
    month = month_of(target.available_at)
    ordinal = sorted((record.available_at, record.record_id) for record in records
                     if month_of(record.available_at) == month).index((target.available_at, target.record_id))
    opened = service.read(ReadRequest(context=DateContext(as_of=as_of), ref=target.record_id))
    assert opened["id"] == target.record_id and reads == [(month, [ordinal])]


def test_publication_builds_only_missing_segment_indexes(tmp_path):
    store, ref = published(tmp_path, revisions(60, START, 60, "r"))      # January and February

    def counts(report):
        return report[SOURCE]["built"], report[SOURCE]["reused"], report[SOURCE]["groups"]["status"]

    assert counts(base_index.persist_environment(store, store.resolve())) == (2, 0, "built")
    # A Source version that keeps every segment (a run that adds nothing) builds nothing.
    same = store.stage(AdapterRun("empty", SOURCE, {}, ()), base_source_version=ref)
    assert same.version_id != ref.version_id
    assert counts(base_index.persist_environment(store, store.publish({SOURCE: same}))) == (0, 2, "reused")
    # A new month builds its own index; the old months' indexes and files are reused as they are.
    later = store.stage(AdapterRun("march", SOURCE, {}, tuple(revisions(10, datetime(2025, 3, 2, tzinfo=UTC), 20,
                                                                          "m", seed=6))), base_source_version=same)
    report = base_index.persist_environment(store, store.publish({SOURCE: later}))
    assert counts(report) == (1, 2, "built")
    assert [(entry["month"], entry["status"]) for entry in report[SOURCE]["segments"]] == [
        ("2025-01", "reused"), ("2025-02", "reused"), ("2025-03", "built")]
