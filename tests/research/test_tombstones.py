"""Tombstones in search: a row gone from a snapshot is hidden from that snapshot's time on.

The fixture snapshot-table Adapter runs over its sample (``tests/fixture_sources/
fixture_snapshot_table``): model-a and model-b on 5 January, model-a gone and model-b revised on
12 January, model-a back and model-c new on 19 January; each snapshot opens at 18:00 UTC.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fixture_sources import write_sample

from worldreset import publication
from worldreset.adapters.snapshot_rows import Snapshot, tombstone
from worldreset.core.models import TOMBSTONE, AdapterRun, AvailabilityEvidence
from worldreset.research.models import DateContext, ReadRequest, SearchRequest, SourcesRequest
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore

SOURCE = "fixture-snapshot-table"


def sample_run(tmp_path: Path) -> AdapterRun:
    from worldreset.adapters.fixture_snapshot_table.adapter import FixtureSnapshotTableAdapter

    raw = tmp_path / "raw"
    return FixtureSnapshotTableAdapter(raw, write_sample(SOURCE, raw)).run(run_id="sample")


def published(tmp_path: Path, run: AdapterRun, settings) -> ResearchService:
    store = RecordStore(tmp_path / "store")
    publication.publish(store, [publication.Change(run, "fresh")], settings=settings)
    return ResearchService(store, settings=settings)


def at(day: int) -> DateContext:
    return DateContext(as_of=datetime(2025, 1, day, 20, tzinfo=UTC))


def rows(service: ResearchService, day: int, **arguments) -> list[list]:
    """Model, score and snapshot of each row (a "visible" column follows when times differ)."""
    found = service.search(SearchRequest(context=at(day), source=SOURCE, limit=50, **arguments))["rows"]
    return [row[:3] for row in found]


def test_the_adapter_emits_one_tombstone_for_the_row_gone_on_the_12th(tmp_path: Path) -> None:
    records = sample_run(tmp_path).records
    assert [(r.logical_key, r.vintage_key, r.payload_kind) for r in records] == [
        ("arena:model-a", "2025-01-05", "row"), ("arena:model-b", "2025-01-05", "row"),
        ("arena:model-b", "2025-01-12", "row"), ("arena:model-a", "deleted:2025-01-12", TOMBSTONE),
        ("arena:model-a", "2025-01-19", "row"), ("arena:model-c", "2025-01-19", "row")]


def test_search_hides_a_deleted_row_from_its_deletion_on(tmp_path: Path, bm25_settings) -> None:
    service = published(tmp_path, sample_run(tmp_path), bm25_settings)
    assert rows(service, 6) == [["model-a", 1200, "2025-01-05"], ["model-b", 1180, "2025-01-05"]]
    assert rows(service, 13) == [["model-b", 1215, "2025-01-12"]]                 # model-a is gone
    assert rows(service, 20) == [["model-a", 1190, "2025-01-19"], ["model-b", 1215, "2025-01-12"],
                                 ["model-c", 1230, "2025-01-19"]]               # and back
    # The history keeps the deleted row's versions; the tombstone itself is never a row.
    history = rows(service, 13, versions="all")
    assert sorted(map(tuple, history)) == [
        ("model-a", 1200, "2025-01-05"), ("model-b", 1180, "2025-01-05"), ("model-b", 1215, "2025-01-12")]
    first = f"{SOURCE}:arena:model-a:2025-01-05"
    relation = service.read(ReadRequest(context=at(13), ref=first))["relation"]
    assert relation == "deleted from the source as of 2025-01-12T18:00:00+00:00"
    # Keyword search ranks only eligible Records: model-a's score of 1200 is not found while the
    # row is deleted.
    assert service.search(SearchRequest(context=at(13), source=SOURCE, query="1200"))["total"] == 0
    assert service.search(SearchRequest(context=at(6), source=SOURCE, query="1200"))["total"] == 1
    counts = {item["source"]: item["visible"] for item in service.sources(SourcesRequest(context=at(13)))["sources"]}
    assert counts[SOURCE]["records"] == 3                                        # 4 visible, 1 is a tombstone


def test_a_later_tombstone_changes_nothing_an_earlier_search_sees(tmp_path: Path, bm25_settings) -> None:
    """Future-only invariance: the Records after an As-of time, the tombstone among them, change
    neither the rows nor the view a search at that time returns."""
    run = sample_run(tmp_path)
    cut = datetime(2025, 1, 6, tzinfo=UTC)
    early = replace(run, records=tuple(r for r in run.records if r.available_at <= cut))
    full = published(tmp_path / "full", run, bm25_settings)
    part = published(tmp_path / "part", early, bm25_settings)
    for arguments in ({}, {"versions": "all"}, {"query": "1200"}):
        a = full.search(SearchRequest(context=at(6), source=SOURCE, **arguments))
        b = part.search(SearchRequest(context=at(6), source=SOURCE, **arguments))
        assert a.get("rows") == b.get("rows") and a["view"] == b["view"]


def test_publication_refuses_tombstones_of_a_source_without_replace_versions(tmp_path: Path) -> None:
    gone = Snapshot("2025-01-12", "2025-01-12", datetime(2025, 1, 12, 18, tzinfo=UTC),
                    AvailabilityEvidence("exact", "source_declared_time", "fixture"), {"url": "https://x.example/"})
    run = AdapterRun("bad", "fixture-candles", {}, (tombstone("fixture-candles", "market_prices", "k", gone, "fixture"),))
    with pytest.raises(publication.PublicationRefused, match="versions"):
        publication.publish(RecordStore(tmp_path), [publication.Change(run, "fresh")])


def test_until_shows_the_board_of_an_earlier_day(tmp_path: Path, bm25_settings) -> None:
    """From 20 January, ``until`` gives the board as it stood then: the latest version as of
    that day, not the latest now; ``since`` alone finds only the rows a snapshot changed."""
    service = published(tmp_path, sample_run(tmp_path), bm25_settings)
    assert rows(service, 20, until="2025-01-06") == [["model-a", 1200, "2025-01-05"], ["model-b", 1180, "2025-01-05"]]
    assert rows(service, 20, until="2025-01-13") == [["model-b", 1215, "2025-01-12"]]
    assert rows(service, 20, filters={"since": "2025-01-19"}) == [["model-a", 1190, "2025-01-19"],
                                                                   ["model-c", 1230, "2025-01-19"]]
