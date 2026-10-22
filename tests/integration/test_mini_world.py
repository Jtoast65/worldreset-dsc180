"""The mini world: every Source's real sample under samples/, published by
scripts/build-mini-world.py and searched at the As-of times its ``EXAMPLES`` name.

The counts are those samples/README.md states; a changed sample or Adapter shows up here.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from fixture_sources import real_source_ids

from worldreset import publication
from worldreset.research.retrieval.settings import RetrievalSettings
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore

REPO = Path(__file__).resolve().parents[2]
# Records, Gaps and the Available-at of the first and last Record per Source when the samples
# run: the table in samples/README.md, "Expected counts".
EXPECTED = {
    "cdc-measles-counter": (7, 2, "2017-06-03T03:59:59.999999Z", "2025-05-31T03:59:59.999999Z"),
    "forecast-news": (288, 14, "2026-08-01T23:59:59.999999Z", "2026-08-02T23:59:59.999999Z"),
    "reddit-comment-bundles": (24, 0, "2019-06-15T23:59:59.999999Z", "2026-08-02T23:59:59.999999Z"),
    "reddit-submissions": (73, 0, "2026-08-01T00:40:50Z", "2026-08-02T23:03:10Z"),
}


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


@pytest.fixture(scope="module")
def script() -> Iterator[ModuleType]:
    """scripts/build-mini-world.py as a module (registered, so its dataclasses resolve)."""
    name = "_build_mini_world_script"
    module_spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / "build-mini-world.py")
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[name] = module
    module_spec.loader.exec_module(module)
    yield module
    sys.modules.pop(name, None)


@pytest.fixture(scope="module")
def world(script: ModuleType, tmp_path_factory: pytest.TempPathFactory):
    """The mini world built once, as the script builds it with nothing configured."""
    root = tmp_path_factory.mktemp("mini-world") / "store"
    settings = script.mini_world_settings(RetrievalSettings())
    report, runs = script.build(root, settings)
    return root, settings, report, runs


def test_samples_are_raw_captures_only_and_small() -> None:
    files = [path for path in (REPO / "samples").rglob("*") if path.is_file()]
    assert not [path for path in (REPO / "samples").rglob("*.lance")]      # no store in samples/
    assert sum(path.stat().st_size for path in files) <= 8 * 1024 * 1024


def test_every_source_ships_a_sample_and_an_example(script: ModuleType) -> None:
    """Every Source the repository ships; the fixture Sources the tests register have none."""
    shipped = set(real_source_ids())
    todo = "README, Adding a Source, steps 3 and 4"
    missing = shipped - set(script.sample_sources(script.SAMPLES))
    assert not missing, f"no samples/<id>/selection.json for {sorted(missing)} ({todo})"
    missing = shipped - set(EXPECTED)
    assert not missing, f"no EXPECTED counts in this test for {sorted(missing)} ({todo})"
    assert set(EXPECTED) == shipped, f"EXPECTED names Sources that are not registered: {sorted(set(EXPECTED) - shipped)}"
    examples = sorted(example.source for example in script.EXAMPLES)
    assert examples == sorted(shipped), (f"scripts/build-mini-world.py EXAMPLES needs exactly one Example "
                                         f"per Source; it has {examples} ({todo})")


def test_news_is_served_by_exact_bm25_unless_the_settings_name_a_retriever(script: ModuleType) -> None:
    assert dict(script.mini_world_settings(RetrievalSettings()).retrievers) == {"forecast-news": "exact-bm25"}
    chosen = RetrievalSettings(retrievers={"forecast-news": "news-hybrid"}, embedder="fake")
    assert script.mini_world_settings(chosen) == chosen


def test_every_source_publishes_its_sample(world) -> None:
    root, _, report, runs = world
    assert {source: (len(run.records), len(run.gaps),
                     min(record.available_at for record in run.records),
                     max(record.available_at for record in run.records))
            for source, run in runs.items()} == \
        {source: (records, gaps, _at(first), _at(last)) for source, (records, gaps, first, last) in EXPECTED.items()}
    assert {source: item.record_count for source, item in report.sources.items()} == \
        {source: expected[0] for source, expected in EXPECTED.items()}
    # Each news day file is a cut of its day, so the run says so and claims no complete day.
    news = runs["forecast-news"]
    assert [gap.time_range for gap in news.gaps if gap.reason == "day_file_subsampled"] == \
        [("2026-08-01", "2026-08-01"), ("2026-08-02", "2026-08-02")]
    assert news.complete_coverage_frontier is None
    assert all("#subsample=150-of-" in capture.url for capture in news.raw_captures)
    # Reddit's samples: days that are not one window, so no frontier. Items removed when the
    # archive captured them, and those whose text only its second fetch restored, are only
    # counted. Each committed page is a copy without author fields, listed under a URL that says
    # so (a page keeping an author key would be an invalid_artifact Gap, and there are none).
    submissions, bundles = runs["reddit-submissions"], runs["reddit-comment-bundles"]
    for run, pages, gone, restored in ((submissions, 7, 91, 6), (bundles, 4, 8, 2)):
        assert run.complete_coverage_frontier is None
        assert (run.manifest.extras["deleted_or_removed"], run.manifest.extras["restored_later"]) == (gone, restored)
        assert len(run.raw_captures) == pages
        assert all(capture.url.endswith("#without=author*") for capture in run.raw_captures)
    assert not [record for record in submissions.records if record.payload["edited_at"]]
    # Every kept comment is in exactly one bundle. The day captured 108 days late has two
    # comments edited before then, each headed as edited and bundled at its edit time; its
    # threads stay under 16,000 characters, so each bundle closes at the end of the UTC day.
    held = [comment for record in bundles.records for comment in record.payload["comment_ids"]]
    assert len(held) == len(set(held)) == bundles.manifest.extras["comments_bundled"] == 194
    edited = {comment: record for record in bundles.records for comment in record.payload["comment_ids"]
              if comment in ("t1_era4pmo", "t1_era93g4")}
    assert {comment: (record.record_id, record.available_at) for comment, record in edited.items()} == {
        "t1_era4pmo": ("reddit-comment-bundles:t3_bzxam2:2019-06-15:1", _at("2019-06-15T23:59:59.999999Z")),
        "t1_era93g4": ("reddit-comment-bundles:t3_bzah9a:2019-06-15:1", _at("2019-06-15T23:59:59.999999Z"))}
    assert "[t1_era93g4 · 2019-06-15 22:40:40 UTC · edited, posted 2019-06-15 22:37:37 UTC" in \
        edited["t1_era93g4"].payload["text"]
    # The busiest threads of 2026 reach 16,000 characters and open at hour ends; none of their
    # bundles reaches 32,000, so none is cut.
    assert {record.logical_key: record.available_at for record in bundles.records
            if record.available_at.minute == 0} == {
        "t3_1vbmn0u:2026-08-01:1": _at("2026-08-01T08:00:00Z"),
        "t3_1vcjboz:2026-08-01:1": _at("2026-08-01T19:00:00Z"),
        "t3_1vcjboz:2026-08-01:2": _at("2026-08-01T23:00:00Z"),
        "t3_1vde4mt:2026-08-02:1": _at("2026-08-02T20:00:00Z"),
        "t3_1vde4mt:2026-08-02:2": _at("2026-08-02T23:00:00Z")}
    assert bundles.manifest.extras["bundles_closed"] == {"at_hour_end": 5, "at_day_end": 19}
    assert set(RecordStore(root).resolve().sources) == set(EXPECTED)


def test_each_example_finds_its_record_only_from_its_available_at(script: ModuleType, world) -> None:
    root, settings, _, _ = world
    service = ResearchService(RecordStore(root), settings=settings)
    for example in script.EXAMPLES:
        assert example.expect in script.search_ids(script.run_example(service, example)), example
        record = service.store.get(record_id=example.expect, as_of=example.as_of)
        assert record.available_at == example.opens, example        # the stated Available-at
        opens = example.opens
        assert example.expect in script.search_ids(script.run_example(service, example, opens, limit=50))
        before = opens - timedelta(microseconds=1)
        assert example.expect not in script.search_ids(script.run_example(service, example, before, limit=50))
        assert service.store.get(record_id=example.expect, as_of=before) is None


def test_rerun_reuses_everything_and_a_foreign_store_is_refused(script: ModuleType, world, tmp_path: Path,
                                                                 monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    root, settings, report, _ = world
    again, _ = script.build(root, settings)
    assert again.previous_environment_version == report.environment_version
    assert all(not source.segments_new and source.segments_kept for source in again.sources.values())
    indexes = [item for key, item in again.indexes.items() if key != "retrievers"]
    assert indexes and all(item["built"] == 0 and item["reused"] for item in indexes)

    monkeypatch.setattr(sys, "argv", ["build-mini-world.py", "--data-root", str(root)])
    script.main()                                    # the command itself, a second re-run
    out = capsys.readouterr().out
    assert out.count("<- expected") == len(script.EXAMPLES)
    assert "time gate broken" not in out and "as the example states" not in out
    assert RecordStore(root).head() not in (report.environment_version, again.environment_version)

    foreign = tmp_path / "store"
    run = script.run_adapter("reddit-submissions", script.SAMPLES / "reddit-submissions", run_id="someone-else")
    publication.publish(RecordStore(foreign), [publication.Change(run, "fresh")], settings=RetrievalSettings())
    with pytest.raises(publication.PublicationRefused, match="did not make"):
        script.build(foreign, RetrievalSettings())
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "notes.txt").write_text("not a store")
    with pytest.raises(publication.PublicationRefused, match="not a store"):
        script.build(tmp_path / "other", RetrievalSettings())


def test_measles_real_first_print_and_later_vintage(world):
    from worldreset.research.models import SearchRequest
    root, settings, _, runs = world
    service = ResearchService(RecordStore(root), settings=settings)
    run = runs['cdc-measles-counter']
    first, later = [r for r in run.records if r.payload['reporting_year'] == 2019]
    request = SearchRequest(context={'as_of': later.available_at}, source='cdc-measles-counter',
                            filters={'reporting_year': 2019}, versions='all')
    assert set(service.search(request)['record_ids']) == {first.record_id, later.record_id}
    request.context.as_of = later.available_at - timedelta(microseconds=1)
    assert service.search(request)['record_ids'] == [first.record_id]
    request.context.as_of = later.available_at
    request.versions = 'latest'
    assert service.search(request)['record_ids'] == [later.record_id]
    request.versions = 'all'
    request.filters = {'reporting_year': 2019, 'updated_on': '2019-05-27'}
    assert service.search(request)['record_ids'] == [first.record_id]
