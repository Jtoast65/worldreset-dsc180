"""Retrieval settings: one immutable value, read once at the process edge.

The environment variables keep their names and meanings; a script's flags replace them
one by one; and a service built from the environment keeps what it read when it was built,
also for the dense Retriever it builds at its first search.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import pickle
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research.embedding import QWEN3_8B, FakeEmbedder, HttpEmbedder
from worldreset.research.models import SearchRequest
from worldreset.research.retrieval import DenseSettings, RetrievalSettings, prepare_environment
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore

AS_OF = datetime(2026, 2, 20, tzinfo=UTC)
# Source ids other than news, of fixture Sources (tests/fixture_sources).
SURVEYS, REPORTS = "fixture-survey-distribution", "fixture-narrative-table"
FILINGS, WIKI = "fixture-amended-filing", "fixture-wiki-revisions"
VARIABLES = ("WORLDRESET_RETRIEVERS", "WORLDRESET_EMBEDDER", "WORLDRESET_EMBEDDING_MODEL", "WORLDRESET_VECTOR_TABLES")


def test_the_environment_variables_keep_their_names_and_meanings() -> None:
    assert RetrievalSettings.from_environment({}) == RetrievalSettings()
    settings = RetrievalSettings.from_environment({
        "WORLDRESET_RETRIEVERS": ' {"forecast-news": "news-hybrid"} ',
        "WORLDRESET_EMBEDDER": "http://127.0.0.1:8080/v1",
        "WORLDRESET_EMBEDDING_MODEL": "qwen3-embedding-8b-q8",
        "WORLDRESET_VECTOR_TABLES": '{"forecast-news": "/data/news.lance"}',
        "WORLDRESET_DATA_ROOT": "/elsewhere"})                                # not a retrieval setting
    assert dict(settings.retrievers) == {"forecast-news": "news-hybrid"}
    assert (settings.embedder, settings.embedding_model) == ("http://127.0.0.1:8080/v1", "qwen3-embedding-8b-q8")
    assert dict(settings.vector_tables) == {"forecast-news": Path("/data/news.lance")}
    assert settings.dense == DenseSettings()                                 # no variable for the knobs
    for variable, value, message in [
            ("WORLDRESET_RETRIEVERS", "forecast-news=news-hybrid", "WORLDRESET_RETRIEVERS must be JSON"),
            ("WORLDRESET_RETRIEVERS", '["news-hybrid"]', "WORLDRESET_RETRIEVERS must be JSON"),
            ("WORLDRESET_RETRIEVERS", '{"forecast-news": 1}', "WORLDRESET_RETRIEVERS must be JSON"),
            ("WORLDRESET_VECTOR_TABLES", "{", "WORLDRESET_VECTOR_TABLES must be JSON"),
            ("WORLDRESET_EMBEDDER", "openai", "must be 'fake' or an http"),
    ]:
        with pytest.raises(ValueError, match=message):
            RetrievalSettings.from_environment({variable: value})


def test_the_value_is_immutable_and_owns_copies() -> None:
    overrides = {"forecast-news": "exact-bm25"}
    settings = RetrievalSettings(retrievers=overrides, embedder="", embedding_model="")
    overrides["forecast-news"] = "news-hybrid"                     # the caller's dict, changed later
    assert dict(settings.retrievers) == {"forecast-news": "exact-bm25"}
    assert (settings.embedder, settings.embedding_model) == (None, None)    # empty means unset
    with pytest.raises(TypeError):
        settings.retrievers[SURVEYS] = "news-hybrid"               # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.embedder = "fake"                                 # type: ignore[misc]
    served = settings.serving([SURVEYS, REPORTS], "bm25-top3")
    assert dict(served.retrievers) == {"forecast-news": "exact-bm25", SURVEYS: "bm25-top3", REPORTS: "bm25-top3"}
    assert dict(settings.retrievers) == {"forecast-news": "exact-bm25"}
    assert served.overrides_for([SURVEYS, FILINGS]) == {SURVEYS: "bm25-top3"}
    with pytest.raises(ValueError, match="index_min_coverage"):
        DenseSettings(index_min_coverage=1.5)


def test_the_value_hashes_and_pickles() -> None:
    """A worker process (a parallel build or evaluation) gets an equal value, and equal values
    hash alike, whatever order their mappings were given in."""
    settings = RetrievalSettings(retrievers={SURVEYS: "exact-bm25", "forecast-news": "news-hybrid"}, embedder="fake",
                                 vector_tables={"forecast-news": "/data/news.lance"}, dense=DenseSettings(small=0))
    same = RetrievalSettings(retrievers={"forecast-news": "news-hybrid", SURVEYS: "exact-bm25"}, embedder="fake",
                             vector_tables={"forecast-news": Path("/data/news.lance")}, dense=DenseSettings(small=0))
    copy = pickle.loads(pickle.dumps(settings))
    assert copy == settings == same and hash(copy) == hash(settings) == hash(same)
    assert copy.report() == settings.report() and dataclasses.replace(copy) == settings
    assert {settings: 1}[same] == 1
    assert settings != dataclasses.replace(settings, dense=DenseSettings())
    assert dataclasses.asdict(settings)["retrievers"] == {"forecast-news": "news-hybrid", SURVEYS: "exact-bm25"}
    with pytest.raises(ValueError, match="ann_probes"):
        DenseSettings(ann_probes=0)


def test_the_query_embedder_and_the_report_follow_the_setting() -> None:
    assert RetrievalSettings().query_embedder(1024) is None
    fake = RetrievalSettings(embedder="fake").query_embedder(16)
    assert isinstance(fake, FakeEmbedder) and fake.dimension == 16
    remote = RetrievalSettings(embedder="http://127.0.0.1:8080/v1").query_embedder(1024)
    assert isinstance(remote, HttpEmbedder) and remote.name == QWEN3_8B
    report = RetrievalSettings(retrievers={"forecast-news": "news-hybrid"}, embedder="http://127.0.0.1:8080/v1",
                               vector_tables={"forecast-news": "/data/news.lance"},
                               dense=DenseSettings(small=0)).report()
    assert json.loads(json.dumps(report)) == report == {
        "retrievers": {"forecast-news": "news-hybrid"},
        "embedder": {"setting": "http://127.0.0.1:8080/v1", "model": QWEN3_8B},
        "vector_tables": {"forecast-news": "/data/news.lance"},
        "dense": {"small": 0, "ann_probes": 20, "index_min_chunks": 20_001, "index_min_coverage": 1.0}}
    assert RetrievalSettings(embedder="fake").report()["embedder"] == {"setting": "fake", "model": FakeEmbedder.name}
    assert RetrievalSettings().report()["embedder"] == {"setting": None, "model": None}


@dataclasses.dataclass(frozen=True)
class SparseSettings:
    """The knobs a new Retriever would add, as the module docstring tells it to."""

    vocabulary: str = "vocab-v1"
    top_terms: int = 64


@dataclasses.dataclass(frozen=True)
class WithSparse(RetrievalSettings):
    sparse: SparseSettings = dataclasses.field(default_factory=SparseSettings)


def test_the_report_has_a_key_for_every_field() -> None:
    """The Embedder's setting and model share ``embedder``; every other field, including the
    knobs a new Retriever adds as a dataclass field, is reported under its own name."""
    names = {item.name for item in dataclasses.fields(RetrievalSettings)} - {"embedding_model"}
    assert set(RetrievalSettings().report()) == names
    extended = WithSparse(sparse=SparseSettings(top_terms=8)).report()
    assert set(extended) == names | {"sparse"} and extended["sparse"] == {"vocabulary": "vocab-v1", "top_terms": 8}
    assert json.loads(json.dumps(extended)) == extended


def parser(**kinds: bool) -> argparse.ArgumentParser:
    out = argparse.ArgumentParser(prog="script", exit_on_error=False)
    RetrievalSettings.add_arguments(out, **kinds)
    return out


def test_a_scripts_flags_replace_their_variables_one_by_one() -> None:
    environ = {"WORLDRESET_RETRIEVERS": json.dumps({WIKI: "news-hybrid"}), "WORLDRESET_EMBEDDER": "fake",
               "WORLDRESET_EMBEDDING_MODEL": "from-the-environment"}
    full = parser(retrievers=True, vector_tables=True)
    given = full.parse_args(["--retriever", "forecast-news=news-hybrid", "--retriever", f"{SURVEYS}=exact-bm25",
                             "--vector-table", "forecast-news=/t.lance", "--embedder", "http://h:1/v1"])
    settings = RetrievalSettings.from_arguments(given, environ)
    assert dict(settings.retrievers) == {"forecast-news": "news-hybrid", SURVEYS: "exact-bm25"}   # replaced, not merged
    assert settings.embedder == "http://h:1/v1" and settings.embedding_model == "from-the-environment"
    assert dict(settings.vector_tables) == {"forecast-news": Path("/t.lance")}
    # No flag given: the environment's settings, exactly.
    assert RetrievalSettings.from_arguments(full.parse_args([]), environ) == RetrievalSettings.from_environment(environ)
    # A flag replaces a malformed variable rather than tripping over it.
    assert RetrievalSettings.from_arguments(parser().parse_args(["--embedder", "fake"]),
                                            {"WORLDRESET_EMBEDDER": "openai"}).embedder == "fake"
    # Only the flags a script asked for exist; a malformed pair is a usage error.
    assert not hasattr(parser().parse_args([]), "retriever")
    with pytest.raises(argparse.ArgumentError, match="takes SOURCE=VALUE"):
        full.parse_args(["--retriever", "forecast-news"])


def article(i: int, when: datetime) -> Record:
    return Record(f"forecast-news:s{i}", "forecast-news", "dated_document_stream", f"s{i}", "source-row", None,
                  when, AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text",
                  {"title": f"Harbor storm {i}", "text": f"The storm closed the harbor on day {i}. Ships waited."},
                  {}, "fixture")


def test_a_service_keeps_the_environment_it_was_built_with(tmp_path, monkeypatch) -> None:
    """``WORLDRESET_EMBEDDER`` used to be read when the dense Retriever was first built, at the
    first ranked search, so a change after start-up still changed behaviour. Now everything is
    read when the service is built, and the Receipt reports what it read."""
    store = RecordStore(tmp_path)
    manifest = store.publish({"forecast-news": store.stage(AdapterRun(
        "run", "forecast-news", {}, tuple(article(i, AS_OF - timedelta(days=3 * i + 1)) for i in range(8))))})
    prepare_environment(store, manifest, RetrievalSettings(retrievers={"forecast-news": "news-hybrid"},
                                                           embedder="fake"))
    for variable in VARIABLES:
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("WORLDRESET_RETRIEVERS", '{"forecast-news": "news-hybrid"}')
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "fake")
    service = ResearchService(store)
    monkeypatch.delenv("WORLDRESET_EMBEDDER")                                 # after start-up
    monkeypatch.setenv("WORLDRESET_RETRIEVERS", '{"forecast-news": "exact-bm25"}')
    response = service.search(SearchRequest(context={"as_of": AS_OF.isoformat()}, query="harbor storm",
                                            source="forecast-news"))
    assert response["results"] and response["receipt"]["retriever"] == "news-hybrid"
    assert response["receipt"]["retriever_overrides"] == {"forecast-news": "news-hybrid"}
    assert response["receipt"]["coverage"]["dense-qwen3-8b-1024"]["model"] == FakeEmbedder.name
    assert service.retrieval.settings == RetrievalSettings(retrievers={"forecast-news": "news-hybrid"}, embedder="fake")
