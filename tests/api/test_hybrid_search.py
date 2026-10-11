"""End to end: news served by the BM25 + dense hybrid through trusted configuration.

A three-month news store is published, its vector segments are built with the fake
Embedder, and the HTTP app is started with trusted settings selecting ``news-hybrid`` for
news (``HYBRID``; one test reads the same configuration from ``WORLDRESET_RETRIEVERS`` and
``WORLDRESET_EMBEDDER``). The search must rank with the hybrid, open dense matches at their
best chunk, state its coverage in the Receipt, ignore Records published after the As-of time,
and fail explicitly when the embedding service is down.
"""

from __future__ import annotations

import asyncio
import os
import random
import socket
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import numpy as np
import pytest

from worldreset.api.app import create_app
from worldreset.clients.http import WorldResetClient, WorldResetHTTPError
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research.chunking import chunk_identity, chunk_record
from worldreset.research.embedding import FakeEmbedder
from worldreset.research.models import SearchRequest
from worldreset.research.projection import line_at, project, wrap_lines
from worldreset.research.retrieval import (
    DenseSettings,
    RetrievalSettings,
    dense,
    prepare_environment,
)
from worldreset.research.service import ResearchError, ResearchService
from worldreset.storage.record_store import RecordStore

AS_OF = datetime(2026, 3, 10, 12, tzinfo=UTC)
NEWS = {"forecast-news": "news-hybrid"}
WIKI = "fixture-wiki-revisions"          # a documents Source on exact BM25 (tests/fixture_sources)
# The trusted configuration of a hybrid experiment; small segments still get an index, and
# closed months are searched through it.
HYBRID = RetrievalSettings(retrievers=NEWS, embedder="fake", dense=DenseSettings(small=0, index_min_chunks=1))
WORDS = ["senate", "vote", "budget", "court", "ruling", "storm", "harbor", "wheat", "price", "drought",
         "bank", "rate", "election", "poll", "strike", "union"]


def article(i: int, when: datetime, rng: random.Random, title: str | None = None) -> Record:
    sentences = [" ".join(rng.choices(WORDS, k=rng.randint(6, 30))).capitalize() + "."
                 for _ in range(rng.randint(3, 90))]
    return Record(f"forecast-news:a{i}", "forecast-news", "dated_document_stream", f"a{i}", "source-row", None,
                  when, AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text",
                  {"title": title or " ".join(rng.choices(WORDS, k=5)).capitalize(),
                   "text": " ".join(sentences), "publisher": "example.com", "url": f"https://example.com/{i}"},
                  {}, "fixture")


def articles(start: int, count: int, first: datetime, days: float, seed: int) -> list[Record]:
    rng = random.Random(seed)
    return [article(start + i, first + timedelta(seconds=rng.randrange(int(days * 86_400))), rng)
            for i in range(count)]


def client_for(store: RecordStore, settings: RetrievalSettings | None = HYBRID) -> WorldResetClient:
    """A client of the app built with ``settings`` (None: read from the environment)."""
    return WorldResetClient("http://test", "key", transport=httpx.ASGITransport(
        app=create_app(store, api_key="key", settings=settings)))


def publish(store: RecordStore, records: list[Record], base=None):
    ref = store.stage(AdapterRun(f"run-{len(records)}-{base is None}", "forecast-news", {}, tuple(records)),
                      base_source_version=base)
    manifest = store.publish({"forecast-news": ref})
    return ref, manifest, prepare_environment(store, manifest, HYBRID)


def view(response: dict) -> str:
    cursor = response.get("cursor")
    return response["view"].replace(cursor, "<cursor>") if cursor else response["view"]


def test_news_hybrid_selected_by_configuration_end_to_end(tmp_path):
    store = RecordStore(tmp_path)
    title_only = article(999, AS_OF - timedelta(days=40), random.Random(7), title="Zeppelin hangar reopens")
    past = articles(0, 45, datetime(2026, 1, 1, tzinfo=UTC), 68, seed=1) + [title_only]
    past = [record for record in past if record.available_at <= AS_OF]
    ref, _, report = publish(store, past)
    built = report["retrievers"]["news-hybrid"]["dense-qwen3-8b-1024"]["forecast-news"]
    assert [entry["status"] for entry in built["segments"]] == ["built"] * 3
    assert all(entry["index"] for entry in built["segments"])

    async def scenario():
        async with client_for(store) as client:
            result = await client.search(as_of=AS_OF.isoformat(), query="zeppelin hangar",
                                         source="forecast-news", limit=5)
            receipt = result["receipt"]
            assert receipt["retriever"] == "news-hybrid"
            assert receipt["retriever_overrides"] == {"forecast-news": "news-hybrid"}
            assert receipt["coverage"] == {"dense-qwen3-8b-1024": {
                "model": FakeEmbedder.name, "dimension": 1024, "top_k": 1_000,
                "vectors": dense.DenseVectors(store, HYBRID).version,
                "sources": {"forecast-news": {"chunks": chunk_identity("forecast-news"), "eligible": len(past),
                                              "with_vectors": len(past), "segments": 3,
                                              "by_index": 2, "not_built": 0}}}}
            # The words are only in the title, so no line of the text holds them: the card
            # opens at the Record's best chunk, where the dense Retriever anchored it.
            card = result["results"][0]
            assert card["id"] == title_only.record_id
            chunks = chunk_record(title_only)
            fake = FakeEmbedder()
            scores = fake.embed_documents([c.text for c in chunks]).astype(float) @ fake.embed_query(
                "zeppelin hangar").astype(float)
            lines = wrap_lines(project(title_only).text)
            assert card["ref"] == f"{title_only.record_id}#L{line_at(lines, chunks[int(np.argmax(scores))].start) + 1}"

            # Every eligible Record is ranked by one part or the other; pages follow one list.
            first = await client.search(as_of=AS_OF.isoformat(), query="storm harbor", source="forecast-news",
                                        limit=10)
            second = await client.search(as_of=AS_OF.isoformat(), cursor=first["cursor"])
            ids = [item["id"] for item in first["results"] + second["results"]]
            assert len(ids) == len(set(ids)) == 20 and second["total"] == first["total"]

            # Records published after the As-of time, in its month and the next, change nothing.
            before = await client.search(as_of=AS_OF.isoformat(), query="storm harbor", source="forecast-news")
            future = articles(100, 30, AS_OF + timedelta(seconds=1), 40, seed=2)
            publish(store, future, base=ref)
            after = await client.search(as_of=AS_OF.isoformat(), query="storm harbor", source="forecast-news")
            assert view(after) == view(before)
            assert after["receipt"]["visible_view_id"] == before["receipt"]["visible_view_id"]
            assert after["receipt"]["coverage"] == before["receipt"]["coverage"]
            assert after["receipt"]["environment_manifest_id"] != before["receipt"]["environment_manifest_id"]

    asyncio.run(scenario())


def test_news_defaults_to_the_hybrid_and_a_trusted_override_selects_bm25(tmp_path, monkeypatch):
    """The news SPEC names news-hybrid; without an override a search goes through it, and the
    override a developer without an embedding server sets serves exact BM25 instead. Both come
    from the environment, read when the app is built."""
    store = RecordStore(tmp_path)
    publish(store, articles(0, 10, datetime(2026, 2, 1, tzinfo=UTC), 20, seed=3))
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "fake")
    monkeypatch.delenv("WORLDRESET_RETRIEVERS")

    async def default():
        async with client_for(store, None) as client:
            result = await client.search(as_of=AS_OF.isoformat(), query="storm", source="forecast-news")
            assert result["receipt"]["retriever"] == "news-hybrid"
            assert "coverage" in result["receipt"] and "retriever_overrides" not in result["receipt"]

    asyncio.run(default())
    monkeypatch.setenv("WORLDRESET_RETRIEVERS", '{"forecast-news": "exact-bm25"}')

    async def overridden():
        async with client_for(store, None) as client:
            result = await client.search(as_of=AS_OF.isoformat(), query="storm", source="forecast-news")
            assert result["receipt"]["retriever"] == "exact-bm25"
            assert result["receipt"]["retriever_overrides"] == {"forecast-news": "exact-bm25"}

    asyncio.run(overridden())


def test_without_an_embedder_the_default_fails_and_names_the_override(tmp_path):
    """No silent fall-back to BM25: the error says how to serve news without an embedding server."""
    store = RecordStore(tmp_path)
    publish(store, articles(0, 10, datetime(2026, 2, 1, tzinfo=UTC), 20, seed=5))
    no_embedder = replace(HYBRID, retrievers={}, embedder=None)

    async def scenario():
        async with client_for(store, no_embedder) as client:
            with pytest.raises(WorldResetHTTPError) as error:
                await client.search(as_of=AS_OF.isoformat(), query="storm", source="forecast-news")
            assert error.value.code == "retriever_unavailable"

    asyncio.run(scenario())
    with pytest.raises(ResearchError) as failure:                # the trusted cause names the way out
        ResearchService(store, settings=no_embedder).search(SearchRequest(
            context={"as_of": AS_OF.isoformat()}, query="storm", source="forecast-news"))
    assert "WORLDRESET_RETRIEVERS" in failure.value.detail["cause"]


def test_an_unreachable_embedding_service_fails_the_search_explicitly(tmp_path):
    store = RecordStore(tmp_path)
    publish(store, articles(0, 10, datetime(2026, 2, 1, tzinfo=UTC), 20, seed=4))
    with socket.socket() as probe:                     # a local port nothing listens on
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    unreachable = replace(HYBRID, embedder=f"http://127.0.0.1:{port}/v1")

    async def scenario():
        async with client_for(store, unreachable) as client:
            with pytest.raises(WorldResetHTTPError) as failure:
                await client.search(as_of=AS_OF.isoformat(), query="storm", source="forecast-news")
            assert failure.value.status_code == 503 and failure.value.code == "retriever_unavailable"
            assert failure.value.view.startswith("Error (retriever_unavailable)")
            # Nothing else depends on the embedding service: listing and reading still work.
            listed = await client.search(as_of=AS_OF.isoformat(), source="forecast-news")
            assert listed["total"] == 10 and listed["receipt"]["retriever"] == "listing"
            assert "retriever_overrides" not in listed["receipt"]          # nothing was ranked
            assert (await client.read(as_of=AS_OF.isoformat(), ref=listed["results"][0]["ref"]))["content"]

    asyncio.run(scenario())


def test_a_month_without_vectors_fails_the_search_instead_of_dropping_dense(tmp_path):
    """Publishing without building the vector segments (or building them for another model)
    is a configuration error: the hybrid must not quietly rank with BM25 alone."""
    store = RecordStore(tmp_path)
    records = articles(0, 10, datetime(2026, 2, 1, tzinfo=UTC), 20, seed=5)
    store.publish({"forecast-news": store.stage(AdapterRun("unbuilt", "forecast-news", {}, tuple(records)))})

    async def scenario():
        async with client_for(store) as client:
            with pytest.raises(WorldResetHTTPError) as failure:
                await client.search(as_of=AS_OF.isoformat(), query="storm", source="forecast-news")
            assert failure.value.status_code == 503 and failure.value.code == "retriever_unavailable"

    asyncio.run(scenario())


def wiki_page(i: int) -> Record:
    return Record(f"{WIKI}:p{i}", WIKI, "fixture", f"p{i}", f"p{i}", 1, AS_OF - timedelta(days=i + 1),
                  AvailabilityEvidence("exact", "source_declared_time", "fixture"), "wikitext_revision",
                  {"page_id": i, "revision_id": i, "wikitext": "storm " * (i + 1) + "harbor"}, {}, "fixture")


def test_first_publication_of_a_future_only_source_does_not_change_an_earlier_search(tmp_path):
    """Future-only invariance: a Source whose Records are all after the As-of time names its
    Retriever whether or not it is published yet, so publishing it leaves the fields the gate
    compares (results, total, view, retriever, visible_view_id, coverage) identical. The Receipt's
    ``indexes`` (gains ``"forecast-news": []``) and ``environment_manifest_id`` change, as they must."""
    store = RecordStore(tmp_path)
    wiki = store.stage(AdapterRun("wiki", WIKI, {}, tuple(wiki_page(i) for i in range(5))))
    store.publish({WIKI: wiki})
    request = SearchRequest(context={"as_of": AS_OF.isoformat()}, query="storm harbor")
    before = ResearchService(store, settings=HYBRID).search(request)
    assert before["results"]

    future = articles(0, 3, AS_OF + timedelta(days=1), 5, seed=3)
    news = store.stage(AdapterRun("future", "forecast-news", {}, tuple(future)))
    manifest = store.publish({WIKI: wiki, "forecast-news": news})
    prepare_environment(store, manifest, HYBRID)
    after = ResearchService(store, settings=HYBRID).search(request)

    assert after["results"] == before["results"] and after["total"] == before["total"]
    assert after["view"] == before["view"]
    for field in ("retriever", "visible_view_id", "coverage"):
        assert after["receipt"].get(field) == before["receipt"].get(field), field
    # A search naming a Source that is not published yet reports the Retriever it will use.
    unpublished = ResearchService(store, settings=HYBRID).search(SearchRequest(
        context={"as_of": AS_OF.isoformat()}, query="storm", source="forecast-news"))
    assert unpublished["receipt"]["retriever"] == "news-hybrid"


def test_unnamed_search_without_forecast_news_needs_no_embedder(tmp_path, monkeypatch):
    """The news Retriever is named even while forecast-news is unpublished; with no Scopes the
    dense side returns nothing before it would embed, so no embedder is needed."""
    for name in [key for key in os.environ if key.startswith("WORLDRESET_")]:
        monkeypatch.delenv(name)
    store = RecordStore(tmp_path)
    wiki = store.stage(AdapterRun("wiki", WIKI, {}, tuple(wiki_page(i) for i in range(5))))
    store.publish({WIKI: wiki})
    response = ResearchService(store).search(SearchRequest(context={"as_of": AS_OF.isoformat()}, query="storm harbor"))
    assert response["results"]
    assert response["receipt"]["retriever"] == "rrf(exact-bm25,news-hybrid)"
