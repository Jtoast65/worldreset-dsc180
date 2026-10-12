"""Publication through its one interface: refusals, carry-forward, indexes before the head
moves, a head that moved, and attachment bytes.

Besides news and Reddit, the Sources are fixture Sources (tests/fixture_sources): wiki revisions
as another Source, a filing Source with an integer filter, and advisories with image Records
whose Adapter runs over a small Raw-capture sample.
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fixture_sources import write_sample

from worldreset import publication
from worldreset.adapters.registry import run_adapter
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Gap, Record
from worldreset.publication import Change, PublicationRefused, PublishedHeadMoved, publish
from worldreset.storage.record_store import RecordStore

AUG = datetime(2026, 8, 1, 12, tzinfo=UTC)
SEP = datetime(2026, 9, 1, 12, tzinfo=UTC)
BM25_NEWS = '{"forecast-news": "exact-bm25"}'
WIKI, FILINGS, ADVISORIES = "fixture-wiki-revisions", "fixture-amended-filing", "fixture-image-advisory"


def record(source: str, name: str, at: datetime) -> Record:
    return Record(f"{source}:{name}", source, "fixture", name, name, None, at,
                  AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text",
                  {"title": f"Synthetic {name}", "text": f"{name} reports on wheat prices."},
                  {"fixture": True}, "fixture")


def run(source: str, run_id: str, *records: Record, gaps: int = 0) -> AdapterRun:
    return AdapterRun(run_id, source, {}, records,
                      gaps=tuple(Gap(source, None, "fixture gap") for _ in range(gaps)))


def news(run_id: str, *names_at: tuple[str, datetime], gaps: int = 0) -> AdapterRun:
    return run("forecast-news", run_id, *(record("forecast-news", n, at) for n, at in names_at), gaps=gaps)


def environments(root: Path) -> list[Path]:
    return sorted((root / "environments").iterdir()) if (root / "environments").exists() else []


def test_merge_carries_other_sources_forward_and_reports_what_it_wrote(tmp_path):
    store = RecordStore(tmp_path)
    first = publish(store, [Change(news("aug", ("a", AUG)), "fresh")])
    assert first.previous_environment_version is None
    assert first.sources["forecast-news"].segments_new == ("2026-08",)
    wiki = publish(store, [Change(run(WIKI, "wiki", record(WIKI, "w", AUG)), "fresh")])
    assert wiki.carried_forward == ("forecast-news",)

    merged = publish(store, [Change(news("sep", ("b", SEP), gaps=2), "merge")])
    report = merged.sources["forecast-news"]
    assert merged.previous_environment_version == wiki.environment_version
    assert store.head() == merged.environment_version
    assert (report.mode, report.record_count_in_run, report.record_count, report.gap_count) == ("merge", 1, 2, 2)
    assert (report.segments_new, report.segments_kept) == (("2026-09",), ("2026-08",))
    assert report.replaced_version_id == first.sources["forecast-news"].source_version.version_id
    assert merged.carried_forward == (WIKI,)
    published = store.resolve().sources
    assert published[WIKI] == wiki.sources[WIKI].source_version      # untouched
    assert published["forecast-news"] == report.source_version
    # Indexes were built for the new month only, before the head moved.
    assert (merged.indexes["forecast-news"]["built"], merged.indexes["forecast-news"]["reused"]) == (1, 1)
    assert merged.indexes[WIKI]["built"] == 0

    # Fresh rebuilds the Source version from the run alone: August is the same dataset, September goes.
    rebuilt = publish(store, [Change(news("again", ("a", AUG)), "fresh")]).sources["forecast-news"]
    assert (rebuilt.segments_new, rebuilt.segments_kept, rebuilt.record_count) == ((), ("2026-08",), 1)


def test_a_failed_index_build_leaves_the_head_unchanged(tmp_path, monkeypatch):
    """News defaults to news-hybrid, whose vector segments need an Embedder. Without one the
    build fails, and it must fail before the head moves, or every later news search fails."""
    for name in ("WORLDRESET_RETRIEVERS", "WORLDRESET_EMBEDDER", "WORLDRESET_VECTOR_TABLES"):
        monkeypatch.delenv(name, raising=False)
    store = RecordStore(tmp_path)
    with pytest.raises(ValueError, match="WORLDRESET_EMBEDDER"):
        publish(store, [Change(news("aug", ("a", AUG)), "fresh")])
    assert store.head() is None and environments(tmp_path) == []      # no head at all, not a broken one

    monkeypatch.setenv("WORLDRESET_RETRIEVERS", BM25_NEWS)
    first = publish(store, [Change(news("aug", ("a", AUG)), "fresh")])
    monkeypatch.delenv("WORLDRESET_RETRIEVERS")
    head, files = (tmp_path / "published-head.json").read_bytes(), environments(tmp_path)
    with pytest.raises(ValueError, match="WORLDRESET_EMBEDDER"):
        publish(store, [Change(news("sep", ("b", SEP)), "merge")])
    assert store.head() == first.environment_version
    assert (tmp_path / "published-head.json").read_bytes() == head and environments(tmp_path) == files


def test_a_stale_expected_head_is_refused(tmp_path):
    store = RecordStore(tmp_path)
    first = publish(store, [Change(news("aug", ("a", AUG)), "fresh")])
    second = publish(store, [Change(news("sep", ("b", SEP)), "merge")])
    files = environments(tmp_path)
    for stale in (first.environment_version, None):
        with pytest.raises(PublishedHeadMoved, match="moved"):
            publish(store, [Change(run(WIKI, "w", record(WIKI, "w", AUG)), "fresh")],
                    expected_head=stale)
    assert store.head() == second.environment_version and environments(tmp_path) == files
    assert not (tmp_path / "sources" / WIKI).exists()            # refused before staging
    pinned = publish(store, [Change(run(WIKI, "w", record(WIKI, "w", AUG)), "fresh")],
                     expected_head=second.environment_version)
    assert pinned.carried_forward == ("forecast-news",)
    assert set(store.resolve().sources) == {"forecast-news", WIKI}


def test_two_sources_published_from_one_head_keep_both(tmp_path):
    """Two people read the same head and each publish their Source onto it. The second is
    refused rather than dropping the first's Source; publishing again from the new head keeps both."""
    store = RecordStore(tmp_path)
    start = publish(store, [Change(news("aug", ("a", AUG)), "fresh")]).environment_version
    wiki = Change(run(WIKI, "wiki", record(WIKI, "w", AUG)), "fresh")
    thread = Change(run("reddit-submissions", "thread", record("reddit-submissions", "q", AUG)), "fresh")

    first = publish(store, [wiki], expected_head=start)
    with pytest.raises(PublishedHeadMoved):
        publish(store, [thread], expected_head=start)
    assert set(store.resolve().sources) == {"forecast-news", WIKI}     # nothing dropped

    retried = publish(store, [thread])                                # reads the head afresh
    assert retried.previous_environment_version == first.environment_version
    assert retried.carried_forward == tuple(sorted(("forecast-news", WIKI)))
    assert set(store.resolve().sources) == {"forecast-news", "reddit-submissions", WIKI}
    assert store.resolve().sources[WIKI] == first.sources[WIKI].source_version


def test_a_head_that_moves_while_indexes_are_built_is_refused(tmp_path, monkeypatch):
    """The head is read at the start and checked again when it is about to move: another
    publication that lands while this one builds its indexes makes this one fail, not win."""
    store = RecordStore(tmp_path)
    publish(store, [Change(news("aug", ("a", AUG)), "fresh")])
    real = publication.prepare_environment
    started, landed = [], []

    def other_publication_lands_first(store_, manifest, settings):
        if not started:                       # only the first build; the other one builds normally
            started.append(manifest)
            other = Change(run(WIKI, "wiki", record(WIKI, "w", AUG)), "fresh")
            landed.append(publish(RecordStore(tmp_path), [other]).environment_version)
        return real(store_, manifest, settings)

    monkeypatch.setattr(publication, "prepare_environment", other_publication_lands_first)
    with pytest.raises(PublishedHeadMoved):
        publish(store, [Change(run("reddit-submissions", "thread", record("reddit-submissions", "q", AUG)), "fresh")])
    assert store.head() == landed[0]
    assert set(store.resolve().sources) == {"forecast-news", WIKI}


@pytest.mark.parametrize("other_source_published", [False, True])
def test_merge_without_a_published_base_is_refused(tmp_path, other_source_published):
    store = RecordStore(tmp_path)
    before = None
    if other_source_published:
        before = publish(store, [Change(run(WIKI, "w", record(WIKI, "w", AUG)),
                                        "fresh")]).environment_version
    with pytest.raises(PublicationRefused, match="use fresh first"):
        publish(store, [Change(news("aug", ("a", AUG)), "merge")])
    assert store.head() == before
    assert not (tmp_path / "sources" / "forecast-news").exists()


def test_an_unregistered_source_is_refused(tmp_path):
    store = RecordStore(tmp_path)
    with pytest.raises(PublicationRefused, match="not registered"):
        publish(store, [Change(run("bls-cpi", "cpi", record("bls-cpi", "c", AUG)), "fresh")])
    assert store.head() is None and not (tmp_path / "sources").exists()


def test_empty_or_malformed_publications_are_refused(tmp_path):
    store = RecordStore(tmp_path)
    publish(store, [Change(news("aug", ("a", AUG)), "fresh")])
    head, files = store.head(), environments(tmp_path)
    refused = {
        "No queryable Records": [Change(run(WIKI, "empty"), "fresh")],
        "no Adapter runs": [],
        "more than once": [Change(news("one", ("b", SEP)), "merge"), Change(news("two", ("c", SEP)), "merge")],
        "fresh or merge": [Change(news("sep", ("b", SEP)), "append")],
    }
    for message, changes in refused.items():
        with pytest.raises(PublicationRefused, match=message):
            publish(store, changes)
    assert store.head() == head and environments(tmp_path) == files
    assert len(list((tmp_path / "sources" / "forecast-news" / "versions").iterdir())) == 1   # nothing staged


def test_a_filter_value_stored_in_another_type_is_refused_before_anything_is_staged(tmp_path):
    """A filing's cik is declared integer; stored as "101" it would match no filter once served."""
    store = RecordStore(tmp_path)
    typed = replace(record(FILINGS, "a", AUG), payload={"primary_html": "<p>10-K</p>", "cik": 101})
    as_text = replace(record(FILINGS, "b", AUG), payload={"primary_html": "<p>10-K</p>", "cik": "101"})
    with pytest.raises(PublicationRefused, match=r"fixture-amended-filing: filter field 'cik' is declared integer, "
                                                 r"but fixture-amended-filing:b stores '101' \(str\)"
                                                 r".*fixture_amended_filing/__init__.py"):
        publish(store, [Change(run(FILINGS, "filings", typed, as_text), "fresh")])
    assert store.head() is None and not (tmp_path / "sources").exists()
    assert publish(store, [Change(run(FILINGS, "filings", typed), "fresh")]).sources[FILINGS].record_count == 1


def test_an_unreadable_head_is_refused(tmp_path):
    (tmp_path / "published-head.json").write_text('{"environment_version":"missing"}')
    with pytest.raises(PublicationRefused, match="cannot be read"):
        publish(RecordStore(tmp_path), [Change(news("aug", ("a", AUG)), "fresh")])
    assert not (tmp_path / "sources").exists()


def advisory_raw(root: Path) -> bytes:
    """One advisory and its cone graphic (cone.png), captured with a selection.json by the
    advisory fixture's sample.py; returns the graphic's bytes."""
    write_sample(ADVISORIES, root)
    return (root / "cone.png").read_bytes()


def test_image_records_get_their_attachment_bytes(tmp_path):
    raw, root = tmp_path / "raw", tmp_path / "store"
    png = advisory_raw(raw)
    store = RecordStore(root)
    advisories = run_adapter(ADVISORIES, raw, run_id="advisories")    # selection.json under the raw root
    assert [r.payload_kind for r in advisories.records].count("image") == 1
    with pytest.raises(PublicationRefused, match="raw root"):
        publish(store, [Change(advisories, "fresh")])            # nowhere to copy the bytes from
    assert store.head() is None

    first = publish(store, [Change(advisories, "fresh", raw)])
    attachment = root / "attachments" / f"{hashlib.sha256(png).hexdigest()}.png"
    assert attachment.read_bytes() == png
    assert first.sources[ADVISORIES].attachments_added == 1
    again = publish(store, [Change(run_adapter(ADVISORIES, raw, run_id="advisories-again"), "merge", raw)])
    assert again.sources[ADVISORIES].attachments_added == 0 and attachment.read_bytes() == png

    attachment.write_bytes(b"not the image")                    # a store whose bytes went bad
    versions = sorted((root / "sources" / ADVISORIES / "versions").iterdir())
    with pytest.raises(PublicationRefused, match="retained attachment differs"):
        publish(store, [Change(run_adapter(ADVISORIES, raw, run_id="advisories-bad"), "merge", raw)])
    assert store.head() == again.environment_version
    assert sorted((root / "sources" / ADVISORIES / "versions").iterdir()) == versions   # refused before staging


def test_an_image_record_whose_capture_is_missing_or_disagrees_is_refused_by_record_id(tmp_path):
    raw, root = tmp_path / "raw", tmp_path / "store"
    advisory_raw(raw)
    advisories = run_adapter(ADVISORIES, raw, run_id="advisories")
    image = next(record for record in advisories.records if record.payload_kind == "image")
    wrong_size = replace(image, payload={**image.payload,
                                         "attachment": {**image.payload["attachment"], "bytes": 1}})
    disagreeing = replace(advisories, records=tuple(wrong_size if r is image else r for r in advisories.records))
    store = RecordStore(root)
    with pytest.raises(PublicationRefused, match=f"{image.record_id}: image Record and retained raw capture disagree"):
        publish(store, [Change(disagreeing, "fresh", raw)])
    (raw / "cone.png").unlink()                                 # the Raw capture is gone
    with pytest.raises(PublicationRefused, match=image.record_id):
        publish(store, [Change(advisories, "fresh", raw)])
    assert store.head() is None and not (root / "sources").exists() and not (root / "attachments").exists()


def test_an_interrupted_attachment_copy_leaves_no_partial_image(tmp_path, monkeypatch):
    """A copy that dies half-way (a crash, a full disk) must not leave part of the image at its
    path, or every later publication of the Source would be refused for a differing attachment."""
    raw, root = tmp_path / "raw", tmp_path / "store"
    png = advisory_raw(raw)
    store = RecordStore(root)
    copy = shutil.copyfile

    def half_then_fail(source, destination):
        Path(destination).write_bytes(Path(source).read_bytes()[: len(png) // 2])
        raise OSError("no space left on device")

    monkeypatch.setattr(shutil, "copyfile", half_then_fail)
    with pytest.raises(OSError, match="no space"):
        publish(store, [Change(run_adapter(ADVISORIES, raw, run_id="advisories"), "fresh", raw)])
    assert store.head() is None and list((root / "attachments").iterdir()) == []   # no image, no temp file

    monkeypatch.setattr(shutil, "copyfile", copy)
    report = publish(store, [Change(run_adapter(ADVISORIES, raw, run_id="advisories-retry"), "fresh", raw)])
    assert report.sources[ADVISORIES].attachments_added == 1
    assert (root / "attachments" / f"{hashlib.sha256(png).hexdigest()}.png").read_bytes() == png


def test_malformed_retrieval_settings_fail_before_anything_is_staged(tmp_path, monkeypatch):
    """Publication reads the retrieval settings first, so a malformed variable stops
    it before staging, not after an Adapter run and its segments were written."""
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "openai")
    store = RecordStore(tmp_path)
    change = Change(run(WIKI, "wiki", record(WIKI, "w", AUG)), "fresh")
    with pytest.raises(ValueError, match="WORLDRESET_EMBEDDER"):
        publish(store, [change])
    assert store.head() is None and not any(tmp_path.rglob("*.lance"))
