"""Embedders and document-vector sources: the fake, the HTTP client and the precomputed table."""

from __future__ import annotations

import json
import socket
from datetime import date

import httpx
import lance
import numpy as np
import pyarrow as pa
import pytest

from worldreset.research.chunking import chunk_text
from worldreset.research.embedding import (
    EMBEDDED,
    MATCHED,
    MISMATCHED,
    MISSING,
    QWEN3_QUERY_PREFIX,
    Embedded,
    EmbeddingUnavailable,
    FakeEmbedder,
    HttpEmbedder,
    PrecomputedTable,
    unit_fp16,
)
from worldreset.research.retrieval import RetrievalSettings


def test_fake_embedder_is_deterministic_unit_fp16_and_rewards_shared_words() -> None:
    fake = FakeEmbedder(64)
    docs = fake.embed_documents(["storm surge hits the coast", "wheat prices fall", "storm warning"])
    assert docs.dtype == np.float16 and docs.shape == (3, 64)
    assert np.allclose(np.linalg.norm(docs.astype(np.float64), axis=1), 1.0, atol=1e-3)
    assert np.array_equal(docs, FakeEmbedder(64).embed_documents(["storm surge hits the coast", "wheat prices fall",
                                                                  "storm warning"]))
    query = fake.embed_query("storm")
    scores = docs.astype(np.float64) @ query.astype(np.float64)
    assert scores[0] > 0 and scores[2] > scores[0] and scores[1] == 0
    # A text's vector does not depend on what else is in the call.
    assert np.array_equal(fake.embed_documents(["wheat prices fall"])[0], docs[1])


def test_unit_fp16_truncates_then_normalises() -> None:
    vectors = np.array([[3.0, 4.0, 100.0], [0.0, 0.0, 5.0]])
    out = unit_fp16(vectors, 2)
    assert out.dtype == np.float16 and np.array_equal(out, np.array([[0.6, 0.8], [0.0, 0.0]], np.float16))
    with pytest.raises(ValueError, match="components"):
        unit_fp16(vectors, 4)


def server(seen: list[dict], width: int = 4096, status: int = 200, shuffle: bool = True) -> httpx.MockTransport:
    """An OpenAI-compatible embedding server: vector i is (i+1, 1, 0, ..., 0, 7) in ``width``
    components, answered out of order, so the client must sort and truncate."""

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append({"url": str(request.url), **body})
        if status != 200:
            return httpx.Response(status, text="model not loaded")
        data = []
        for i, text in enumerate(body["input"]):
            vector = [0.0] * width
            vector[0], vector[1], vector[-1] = len(text), 1.0, 7.0
            data.append({"index": i, "embedding": vector, "object": "embedding"})
        return httpx.Response(200, json={"data": data[::-1] if shuffle else data, "model": body["model"]})

    return httpx.MockTransport(handle)


def test_http_embedder_sends_documents_plainly_and_queries_with_the_instruction() -> None:
    seen: list[dict] = []
    embedder = HttpEmbedder("http://embed.test:8080", dimension=2, batch_size=2, transport=server(seen))
    docs = embedder.embed_documents(["a", "bbb", "cc", "dddd", "e"])
    assert [request["input"] for request in seen] == [["a", "bbb"], ["cc", "dddd"], ["e"]]
    assert {request["url"] for request in seen} == {"http://embed.test:8080/v1/embeddings"}
    assert {request["model"] for request in seen} == {"Qwen/Qwen3-Embedding-8B"}
    # Truncated to 2 components (the 7.0 in the last component is dropped), then unit length.
    expected = unit_fp16(np.array([[len(t), 1.0] for t in ["a", "bbb", "cc", "dddd", "e"]]), 2)
    assert docs.dtype == np.float16 and np.array_equal(docs, expected)
    seen.clear()
    query = HttpEmbedder("http://embed.test/v1/", dimension=2, transport=server(seen)).embed_query("storm")
    assert seen[0]["input"] == [QWEN3_QUERY_PREFIX + "storm"] and seen[0]["url"] == "http://embed.test/v1/embeddings"
    assert np.array_equal(query, unit_fp16(np.array([len(QWEN3_QUERY_PREFIX) + 5, 1.0]), 2))


def test_http_embedder_fails_explicitly() -> None:
    with pytest.raises(EmbeddingUnavailable, match="answered HTTP 503"):
        HttpEmbedder("http://embed.test", transport=server([], status=503)).embed_query("q")
    with pytest.raises(EmbeddingUnavailable, match="shape"):
        HttpEmbedder("http://embed.test", dimension=1024, transport=server([], width=768)).embed_query("q")

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(EmbeddingUnavailable, match="unreachable"):
        HttpEmbedder("http://embed.test", transport=httpx.MockTransport(refuse)).embed_documents(["x"])
    with socket.socket() as probe:                     # a local port nothing listens on
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(EmbeddingUnavailable, match="unreachable"):
        HttpEmbedder(f"http://127.0.0.1:{port}/v1", timeout=5).embed_query("q")

    def answer(body: str) -> httpx.MockTransport:
        return httpx.MockTransport(lambda request: httpx.Response(200, content=body.encode()))

    vector = ",".join(["1.0"] * 8)
    with pytest.raises(EmbeddingUnavailable, match="not one vector for each"):     # the same index twice
        HttpEmbedder("http://e.test", dimension=8, batch_size=2, transport=answer(
            f'{{"data": [{{"index": 0, "embedding": [{vector}]}}, {{"index": 0, "embedding": [{vector}]}}]}}'
        )).embed_documents(["a", "b"])
    with pytest.raises(EmbeddingUnavailable, match="non-finite"):           # Python's json reads NaN
        HttpEmbedder("http://e.test", dimension=8, transport=answer(
            '{"data": [{"index": 0, "embedding": [' + ",".join(["NaN"] * 8) + "]}]}")).embed_query("q")


def test_http_embedder_sends_one_document_per_request_by_default() -> None:
    """A document's vector must not depend on the other texts of its request."""
    seen: list[dict] = []
    HttpEmbedder("http://embed.test", dimension=2, transport=server(seen)).embed_documents(["a", "b", "c"])
    assert [request["input"] for request in seen] == [["a"], ["b"], ["c"]]


def futuresim_table(path, rows: list[tuple[str, int, str]], width: int = 48):
    """A tiny Lance table with the columns of shash42/forecast-news-embeddings. The vector of
    (article, chunk) is (chunk+1, 2, 0, ..., 0, 9), so truncation and scaling are visible."""
    vectors = np.zeros((len(rows), width), np.float32)
    for i, (_, index, _) in enumerate(rows):
        vectors[i, 0], vectors[i, 1], vectors[i, -1] = index + 1, 2.0, 9.0
    table = pa.table({
        "chunk_id": [f"{article}_chunk{index}" for article, index, _ in rows],
        "article_id": [article for article, _, _ in rows],
        "chunk_index": pa.array([index for _, index, _ in rows], pa.int32()),
        "title": ["t"] * len(rows), "source": ["example.com"] * len(rows),
        "date": pa.array([date(2026, 8, 1)] * len(rows), pa.date32()),
        "content": [content for _, _, content in rows],
        "vector": pa.FixedSizeListArray.from_arrays(pa.array(vectors.reshape(-1)), width)})
    lance.write_dataset(table, str(path))
    return path


def test_precomputed_table_reuses_vectors_only_for_identical_chunk_texts(tmp_path) -> None:
    sentence = "The port closed. " * 150                    # about 2,500 characters: two chunks
    same = chunk_text(sentence.strip(), "Storm nears")
    assert len(same) == 2
    rows = [("same", 0, same[0].text.replace(" ", "  ")),    # whitespace differs only: still equal
            ("same", 1, same[1].text.replace("\n\n", "\n")),
            ("edited", 0, same[0].text), ("edited", 1, same[1].text + " Extra."),
            ("fewer", 0, same[0].text)]
    table = PrecomputedTable(futuresim_table(tmp_path / "news.lance", rows), dimension=2, batch=2)
    items = [("forecast-news:same", same), ("forecast-news:edited", same), ("forecast-news:fewer", same),
             ("forecast-news:absent", same), ("fixture-wiki-revisions:same", same)]
    found = table.chunk_vectors(items)
    assert [item.status for item in found] == [MATCHED, MISMATCHED, MISMATCHED, MISSING, MISSING]
    assert table.verify(items) == [item.status for item in found]
    assert found[0].vectors.dtype == np.float16
    assert np.array_equal(found[0].vectors, unit_fp16(np.array([[1.0, 2.0], [2.0, 2.0]]), 2))
    assert all(item.vectors is None for item in found[1:])
    assert table.name == "Qwen/Qwen3-Embedding-8B"


def test_precomputed_table_rejects_a_table_without_its_columns(tmp_path) -> None:
    lance.write_dataset(pa.table({"article_id": ["a"], "content": ["x"]}), str(tmp_path / "bad.lance"))
    with pytest.raises(ValueError, match="lacks the columns"):
        PrecomputedTable(tmp_path / "bad.lance")
    with pytest.raises(ValueError, match="at least 4096"):
        PrecomputedTable(futuresim_table(tmp_path / "narrow.lance", [("a", 0, "x")]), dimension=4096)


def test_embedded_documents_follow_each_records_chunks() -> None:
    fake = FakeEmbedder(32)
    first, second = chunk_text("One. Two.", "A"), chunk_text("Three.", "B")
    found = Embedded(fake).chunk_vectors([("r1", first), ("r2", second), ("r3", [])])
    assert [item.status for item in found] == [EMBEDDED] * 3
    assert np.array_equal(found[0].vectors, fake.embed_documents([chunk.text for chunk in first]))
    assert found[1].vectors.shape == (1, 32) and found[2].vectors.shape == (0, 32)


def test_configuration_comes_from_the_environment(monkeypatch) -> None:
    """The Embedder settings are read at the process edge (``RetrievalSettings.from_environment``)."""
    monkeypatch.delenv("WORLDRESET_EMBEDDER", raising=False)
    assert RetrievalSettings.from_environment().query_embedder(1024) is None
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "fake")
    assert isinstance(RetrievalSettings.from_environment().query_embedder(16), FakeEmbedder)
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "http://127.0.0.1:8080/v1")
    monkeypatch.setenv("WORLDRESET_EMBEDDING_MODEL", "qwen3-embedding-8b-q8")
    remote = RetrievalSettings.from_environment().query_embedder(1024)
    assert isinstance(remote, HttpEmbedder) and remote.name == "qwen3-embedding-8b-q8"
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "openai")
    with pytest.raises(ValueError, match="fake"):
        RetrievalSettings.from_environment()
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "fake")
    monkeypatch.setenv("WORLDRESET_VECTOR_TABLES", '{"forecast-news": "/data/news.lance"}')
    assert {k: str(v) for k, v in RetrievalSettings.from_environment().vector_tables.items()} == {
        "forecast-news": "/data/news.lance"}
