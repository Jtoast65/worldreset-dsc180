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
    "forecast-news": (288, 14, "2026-08-01T23:59:59.999999Z", "2026-08-02T23:59:59.999999Z"),
    "reddit": (267, 0, "2019-06-15T00:15:17Z", "2026-08-02T23:52:32Z"),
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
    # Reddit's sample: a day captured 108 days late, whose two edited comments open at their
    # edits, and days that are not one window, so no frontier. Items removed when the archive
    # captured them, and those whose text only its second fetch restored, are only counted.
    reddit = runs["reddit"]
    assert {record.record_id: record.available_at for record in reddit.records if record.payload["edited_at"]} == {
        "reddit:t1_era4pmo:edited-1560636139": _at("2019-06-15T22:02:19Z"),
        "reddit:t1_era93g4:edited-1560638440": _at("2019-06-15T22:40:40Z")}
    assert reddit.complete_coverage_frontier is None
    assert reddit.manifest.extras["deleted_or_removed"] == {"submission": 91, "comment": 8}
    assert reddit.manifest.extras["restored_later"] == {"submission": 6, "comment": 2}
    # Each committed page is a copy without author fields, listed under a URL that says so (a page
    # keeping an author key would be an invalid_artifact Gap, and there are none).
    assert len(reddit.raw_captures) == 11
    assert all(capture.url.endswith("#without=author*") for capture in reddit.raw_captures)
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
    run = script.run_adapter("reddit", script.SAMPLES / "reddit", run_id="someone-else")
    publication.publish(RecordStore(foreign), [publication.Change(run, "fresh")], settings=RetrievalSettings())
    with pytest.raises(publication.PublicationRefused, match="did not make"):
        script.build(foreign, RetrievalSettings())
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "notes.txt").write_text("not a store")
    with pytest.raises(publication.PublicationRefused, match="not a store"):
        script.build(tmp_path / "other", RetrievalSettings())
