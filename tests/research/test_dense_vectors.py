"""The dense Retriever: exact best-chunk cosine, the index path, the cut-off, coverage and its errors.

The oracle below embeds every eligible Record's chunks again with the fake Embedder and
scores them with plain numpy; DenseVectors, reading its stored vector segments, must return
the same Records, bit-identical scores and the same anchors.
"""

from __future__ import annotations

import random
import socket
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import lance
import numpy as np
import pyarrow as pa
import pytest

from worldreset.adapters.registry import specs
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research import lexical_index as lx
from worldreset.research.base_index import BaseIndexes
from worldreset.research.chunking import chunk_identity, chunk_record
from worldreset.research.embedding import (
    EmbeddingUnavailable,
    FakeEmbedder,
    HttpEmbedder,
    PrecomputedTable,
)
from worldreset.research.retrieval import DenseSettings, DenseVectors, RetrievalSettings, Scope
from worldreset.research.retrieval import vector_segments as vs
from worldreset.storage.record_store import RecordStore, month_of

AS_OF = datetime(2025, 3, 20, tzinfo=UTC)
WORDS = ["storm", "surge", "coast", "wheat", "harvest", "price", "court", "ruling", "vote", "senate",
         "bank", "rate", "port", "ship", "drought", "rain"]
PLAIN = RetrievalSettings()                                              # nothing configured
INDEXED = RetrievalSettings(dense=DenseSettings(index_min_chunks=1))     # even a tiny segment gets an index
BY_INDEX = RetrievalSettings(dense=DenseSettings(small=0))               # closed segments searched through it


def article(source_id: str, i: int, when: datetime, rng: random.Random) -> Record:
    sentences = [" ".join(rng.choices(WORDS, k=rng.randint(5, 40))).capitalize() + "."
                 for _ in range(rng.randint(1, 120))]                  # up to about 3 chunks
    return Record(f"{source_id}:n{i}", source_id, "fixture", f"n{i}", "source-row", None, when,
                  AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text",
                  {"title": " ".join(rng.choices(WORDS, k=4)), "text": " ".join(sentences),
                   "publisher": rng.choice(["a.com", "b.com"])}, {}, "fixture")


def news(count: int, start: datetime, days: int, seed: int) -> list[Record]:
    rng = random.Random(seed)
    return [article("forecast-news", seed * 1000 + i, start + timedelta(seconds=rng.randrange(days * 86_400)), rng)
            for i in range(count)]


def publish(store: RecordStore, records: list[Record], base=None):
    ref = store.stage(AdapterRun(f"run{random.random()}", "forecast-news", {}, tuple(records)),
                      base_source_version=base)
    return ref, store.publish({"forecast-news": ref})


def scopes(store: RecordStore, manifest, as_of: datetime = AS_OF, keep=lambda ordinal: True) -> list[Scope]:
    indexes, out = BaseIndexes(store), []
    for segment in store.source_version(manifest.sources["forecast-news"]).segments:
        if segment.first_available_at > as_of:
            break
        index = indexes.segment(segment)
        n = index.visible_count(lx.micros(as_of))
        out.append(Scope(segment, index, np.array([o for o in range(n) if keep(o)], np.int64), n,
                         closed=segment.month < month_of(as_of)))
    return out


def oracle(records: list[Record], query: str, as_of: datetime, top_k: int, keep=lambda record: True):
    """Best-chunk cosine of every visible kept Record, recomputed from scratch."""
    fake = FakeEmbedder()
    target = fake.embed_query(query).astype(np.float64)
    scored = []
    for record in records:
        if record.available_at > as_of or not keep(record):
            continue
        chunks = chunk_record(record)
        scores = fake.embed_documents([chunk.text for chunk in chunks]).astype(np.float64) @ target
        best = int(np.argmax(scores))                                  # the earliest best chunk
        if scores[best] > 0:
            scored.append((record.record_id, float(scores[best]), chunks[best].start))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored[:top_k]


def listing(ranked) -> list[tuple[str, float, int | None]]:
    return [(c.record_id, c.score, c.anchor) for c in ranked]


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    """Three months of news; January and February closed at the As-of time (with an index)."""
    store = RecordStore(tmp_path_factory.mktemp("dense"))
    records = news(90, datetime(2025, 1, 1, tzinfo=UTC), 85, seed=1)
    _, manifest = publish(store, records)
    report = DenseVectors(store, INDEXED, embedder=FakeEmbedder()).prepare(manifest)
    return store, manifest, records, report


def test_dense_scores_equal_a_brute_force_oracle_with_the_cut_off(corpus) -> None:
    store, manifest, records, report = corpus
    assert [entry["index"] is not None for entry in report["forecast-news"]["segments"]] == [True, True, True]
    for top_k in (1_000, 7):
        dense = DenseVectors(store, PLAIN, embedder=FakeEmbedder(), top_k=top_k)
        for query in ("storm surge coast", "court ruling senate vote", "rain"):
            assert listing(dense.rank(query, scopes(store, manifest))) == oracle(records, query, AS_OF, top_k)
            # A filter is applied before ranking: the cut-off is over eligible Records only.
            kept = dense.rank(query, scopes(store, manifest, keep=lambda o: o % 3 == 0))
            assert all(c.ordinal % 3 == 0 for c in kept) and len(kept) <= top_k


def test_the_index_path_proposes_and_exact_arithmetic_scores(corpus) -> None:
    store, manifest, records, _ = corpus
    dense = DenseVectors(store, BY_INDEX, embedder=FakeEmbedder())
    now = scopes(store, manifest)
    visible = sum(r.available_at <= AS_OF for r in records)
    statement = dense.coverage(now)["dense-qwen3-8b-1024"]
    assert statement["sources"]["forecast-news"] == {
        "chunks": chunk_identity("forecast-news"), "eligible": visible, "with_vectors": visible, "segments": 3,
        "by_index": 2, "not_built": 0}
    assert (statement["model"], statement["dimension"], statement["top_k"]) == (FakeEmbedder.name, 1024, 1_000)
    # On segments this small the index returns every candidate, so the result is exact.
    assert listing(dense.rank("wheat harvest drought", now)) == oracle(records, "wheat harvest drought", AS_OF, 1_000)
    publishers = {r.record_id: r.payload["publisher"] for r in records}
    filtered = [Scope(s.segment, s.index, np.array([o for o in s.eligible if publishers[s.index.record_ids[o]] == "a.com"],
                                                   np.int64), s.n_visible, s.closed) for s in now]
    assert listing(dense.rank("wheat harvest drought", filtered)) == oracle(
        records, "wheat harvest drought", AS_OF, 1_000, keep=lambda r: r.payload["publisher"] == "a.com")


def test_the_as_of_month_is_never_searched_through_an_index(corpus) -> None:
    store, manifest, _, _ = corpus
    dense = DenseVectors(store, BY_INDEX, embedder=FakeEmbedder())
    march = [scope for scope in scopes(store, manifest, as_of=datetime(2025, 3, 31, 23, tzinfo=UTC))
             if scope.segment.month == "2025-03"]
    assert march[0].n_visible == march[0].segment.record_count and not march[0].closed
    assert dense.coverage(march)["dense-qwen3-8b-1024"]["sources"]["forecast-news"]["by_index"] == 0


def futuresim_table(path, rows: list[tuple[str, int, str, np.ndarray]]) -> None:
    lance.write_dataset(pa.table({
        "chunk_id": [f"{a}_chunk{i}" for a, i, _, _ in rows], "article_id": [a for a, _, _, _ in rows],
        "chunk_index": pa.array([i for _, i, _, _ in rows], pa.int32()), "title": ["t"] * len(rows),
        "source": ["s"] * len(rows), "date": ["2025-01-01"] * len(rows), "content": [c for _, _, c, _ in rows],
        "vector": pa.FixedSizeListArray.from_arrays(
            pa.array(np.stack([v for _, _, _, v in rows]).astype(np.float32).reshape(-1)), 1024)}), str(path))


def test_records_without_reused_vectors_are_a_stated_gap(tmp_path) -> None:
    store = RecordStore(tmp_path / "store")
    records = news(12, datetime(2025, 1, 2, tzinfo=UTC), 20, seed=3)
    empty = Record("forecast-news:empty", "forecast-news", "fixture", "empty", "source-row", None, records[0].available_at,
                   AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text", {"title": None, "text": ""},
                   {}, "fixture")
    _, manifest = publish(store, records + [empty])
    fake, rows = FakeEmbedder(), []
    for n, record in enumerate(records):
        if n % 3 == 2:
            continue                                        # missing from the table
        chunks = chunk_record(record)
        vectors = fake.embed_documents([chunk.text for chunk in chunks])
        for chunk, vector in zip(chunks, vectors, strict=True):
            text = chunk.text + (" (edited)" if n % 3 == 1 else "")      # mismatched text
            rows.append((record.record_id.split(":", 1)[1], chunk.index, text.replace(" ", "  "), vector))
    futuresim_table(tmp_path / "news.lance", rows)
    table = PrecomputedTable(tmp_path / "news.lance", model=FakeEmbedder.name, dimension=1024)
    builder = DenseVectors(store, INDEXED, embedder=fake, documents=table)
    [built] = builder.prepare(manifest)["forecast-news"]["segments"]
    assert built["statuses"] == {"matched": 4, "mismatched": 4, "missing": 4, "no text": 1}
    assert built["with_vectors"] == 4 and built["index"] is None        # not fully covered: no index
    segment = store.source_version(manifest.sources["forecast-news"]).segments[0]
    reasons = {rid: reason for _, rid, reason in vs.without_vectors(store.root, builder.version, segment.identity)}
    assert reasons["forecast-news:empty"] == "no text" and sorted(set(reasons.values())) == [
        "mismatched", "missing", "no text"]
    meta = vs.read_meta(store.root, builder.version, segment.identity)
    assert meta["vectors_from"] == "precomputed table news.lance" and meta["chunker"] == "sentences-2048-title-v1"
    assert builder.version == f"dense-qwen3-8b-1024-{meta['fingerprint']}"
    dense = DenseVectors(store, PLAIN, embedder=fake)
    now = scopes(store, manifest)
    ranked = dense.rank(" ".join(WORDS), now)
    returned = {c.record_id for c in ranked}
    assert returned and not returned & set(reasons)              # only Records with vectors
    assert dense.coverage(now)["dense-qwen3-8b-1024"]["sources"]["forecast-news"] == {
        "chunks": chunk_identity("forecast-news"), "eligible": 13, "with_vectors": 4, "segments": 1,
        "by_index": 0, "not_built": 0}
    # A lower coverage policy adds the index to the stored segment; vectors and results stay.
    builder = DenseVectors(store, RetrievalSettings(dense=DenseSettings(index_min_chunks=1, index_min_coverage=0.3)),
                           embedder=fake, documents=table)
    [indexed] = builder.prepare(manifest)["forecast-news"]["segments"]
    assert indexed["status"] == "indexed" and indexed["index"]["type"] == "IVF_SQ"
    assert vs.read_meta(store.root, builder.version, segment.identity)["index"] == indexed["index"]
    assert listing(DenseVectors(store, PLAIN, embedder=fake).rank(" ".join(WORDS), now)) == listing(ranked)
    assert builder.prepare(manifest)["forecast-news"]["reused"] == 1


def test_vectors_of_another_model_are_never_compared(corpus, tmp_path) -> None:
    store, manifest, _, _ = corpus

    class Other(FakeEmbedder):
        name = "another-model"

    other = DenseVectors(store, PLAIN, embedder=Other())
    now = scopes(store, manifest)
    # Its vectors live under another fingerprint, which nothing has built: the search fails
    # rather than rank without them.
    assert other.version != DenseVectors(store, PLAIN, embedder=FakeEmbedder()).version
    with pytest.raises(EmbeddingUnavailable, match="no vectors for forecast-news 2025-01"):
        other.rank("storm", now)
    assert other.coverage(now)["dense-qwen3-8b-1024"]["sources"]["forecast-news"]["not_built"] == 3
    # A build refuses document vectors of another model than the queries'.
    fresh = RecordStore(tmp_path / "store")
    _, fresh_manifest = publish(fresh, news(3, datetime(2025, 1, 3, tzinfo=UTC), 5, seed=7))
    futuresim_table(tmp_path / "qwen.lance", [("x", 0, "x", np.ones(1024))])
    mixed = DenseVectors(fresh, PLAIN, embedder=FakeEmbedder(), documents=PrecomputedTable(tmp_path / "qwen.lance"))
    with pytest.raises(ValueError, match="document vectors are Qwen/Qwen3-Embedding-8B"):
        mixed.prepare(fresh_manifest)


def test_a_search_without_a_usable_query_vector_fails_explicitly(corpus, monkeypatch) -> None:
    """No Embedder configured fails the search, and only the settings passed in configure one:
    the environment is not read here, at the first search or ever. Settings are required, so a
    factory that forgets to pass them fails when it builds the Retriever."""
    store, manifest, _, _ = corpus
    now = scopes(store, manifest)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(EmbeddingUnavailable, match="unreachable"):
        DenseVectors(store, PLAIN, embedder=HttpEmbedder(f"http://127.0.0.1:{port}", timeout=5)).rank("storm", now)
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "fake")
    with pytest.raises(EmbeddingUnavailable, match="WORLDRESET_EMBEDDER"):
        DenseVectors(store, PLAIN).rank("storm", now)
    with pytest.raises(TypeError, match="settings"):
        DenseVectors(store)                                   # type: ignore[call-arg]
    assert DenseVectors(store, RetrievalSettings(embedder="fake")).rank("storm", now)

    class Broken(FakeEmbedder):
        def __init__(self, value: float) -> None:
            super().__init__()
            self.value = value

        def embed_query(self, text: str) -> np.ndarray:
            return np.full(self.dimension, self.value, np.float16)

    for value in (0.0, float("nan"), float("inf")):        # each would score every Record 0 or NaN
        with pytest.raises(EmbeddingUnavailable, match="unit vector"):
            DenseVectors(store, PLAIN, embedder=Broken(value)).rank("storm", now)


def test_ties_at_the_cut_off_are_broken_by_record_id_across_segments(tmp_path) -> None:
    store = RecordStore(tmp_path)
    rng = random.Random(11)
    twins = [Record(f"forecast-news:t{i}", "forecast-news", "fixture", f"t{i}", "source-row", None,
                    datetime(2025, 1 + i % 3, 10 + i, tzinfo=UTC),
                    AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text",
                    {"title": "Harbor storm", "text": "The storm closed the harbor."}, {}, "fixture") for i in range(6)]
    others = [article("forecast-news", 500 + i, datetime(2025, 1, 2, tzinfo=UTC) + timedelta(days=3 * i), rng)
              for i in range(20)]
    _, manifest = publish(store, twins + others)
    DenseVectors(store, INDEXED, embedder=FakeEmbedder()).prepare(manifest)
    as_of = datetime(2025, 3, 31, tzinfo=UTC)
    for top_k in (1, 2, 4, 7):
        dense = DenseVectors(store, PLAIN, embedder=FakeEmbedder(), top_k=top_k)
        assert listing(dense.rank("harbor storm", scopes(store, manifest, as_of))) == oracle(
            twins + others, "harbor storm", as_of, top_k)
    assert [c.record_id for c in DenseVectors(store, PLAIN, embedder=FakeEmbedder(), top_k=4).rank(
        "harbor storm", scopes(store, manifest, as_of))] == [f"forecast-news:t{i}" for i in range(4)]


def test_an_as_of_time_at_midnight_on_the_first(tmp_path) -> None:
    """At 2025-03-01T00:00:00Z February is closed and a Record of that very instant is
    visible in a March segment that is not."""
    store = RecordStore(tmp_path)
    midnight = datetime(2025, 3, 1, tzinfo=UTC)
    rng = random.Random(12)
    records = news(20, datetime(2025, 1, 10, tzinfo=UTC), 45, seed=12) + [article("forecast-news", 900, midnight, rng),
                                                                          article("forecast-news", 901,
                                                                                  midnight + timedelta(seconds=1), rng)]
    _, manifest = publish(store, records)
    DenseVectors(store, INDEXED, embedder=FakeEmbedder()).prepare(manifest)
    at = scopes(store, manifest, midnight)
    assert [(scope.segment.month, scope.closed, scope.n_visible) for scope in at][-1] == ("2025-03", False, 1)
    assert all(scope.closed for scope in at[:-1])
    dense = DenseVectors(store, PLAIN, embedder=FakeEmbedder())
    assert listing(dense.rank("storm surge", at)) == oracle(records, "storm surge", midnight, 1_000)


def test_the_index_prunes_only_inside_the_eligible_set(tmp_path, monkeypatch) -> None:
    """A closed segment whose index really skips lists: what it proposes is eligible, scored
    exactly, and the same on every call and in every process."""
    rng = np.random.default_rng(5)
    rows, records, dimension = 6_000, 3_000, 64
    centers = rng.standard_normal((40, dimension))
    vectors = centers[rng.integers(0, 40, rows)] + 0.4 * rng.standard_normal((rows, dimension))
    vectors = (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(np.float16)
    path = tmp_path / "chunks.lance"
    lance.write_dataset(pa.table({
        "chunk": pa.array(np.arange(rows, dtype=np.int32)), "ordinal": pa.array((np.arange(rows) // 2).astype(np.int32)),
        "offset": pa.array(np.arange(rows, dtype=np.int64) % 2 * 100),
        "vector": pa.FixedSizeListArray.from_arrays(pa.array(vectors.reshape(-1), pa.float16()), dimension)}), str(path))
    lance.dataset(str(path)).create_index("vector", "IVF_SQ", metric="cosine", num_partitions=32)
    identity = ("forecast-news", "2025-01", "0" * 64)
    segment = vs.VectorSegment(identity, records, lance.dataset(str(path)), np.arange(0, rows + 1, 2, dtype=np.int64),
                               np.arange(rows, dtype=np.int64) % 2 * 100, True)
    index = SimpleNamespace(record_ids=[f"forecast-news:r{i:05d}" for i in range(records)], identity=identity)
    query = (centers[3] / np.linalg.norm(centers[3])).astype(np.float16)

    class Fixed:
        name, dimension = "fixed", 64

        def embed_query(self, text):
            return query

    probes = RetrievalSettings(dense=DenseSettings(small=0, ann_probes=2))         # 2 of 32 lists
    proposed = []
    original = vs.VectorSegment.nearest
    monkeypatch.setattr(vs.VectorSegment, "nearest",
                        lambda self, *args: proposed.append(found := original(self, *args)) or found)

    def ranked(keep):
        dense = DenseVectors(SimpleNamespace(root=tmp_path), probes, embedder=Fixed(), dimension=64, top_k=20)
        dense._segments[identity] = segment
        scope = Scope(SimpleNamespace(identity=identity, month="2025-01", source_id="forecast-news"), index,
                      np.array([o for o in range(records) if keep(o)], np.int64), records, closed=True)
        return dense.rank("q", [scope])

    everything = ranked(lambda o: True)
    assert len(proposed[-1]) < records                              # the index skipped most lists
    exact = (vectors.astype(np.float64) @ query.astype(np.float64)).reshape(records, 2).max(axis=1)
    assert [c.score for c in everything] == [float(exact[c.ordinal]) for c in everything]
    assert listing(ranked(lambda o: True)) == listing(everything)   # another instance, a cold cache
    odd = ranked(lambda o: o % 2 == 1)
    assert odd and all(c.ordinal % 2 == 1 for c in odd) and set(proposed[-1]) <= set(range(1, records, 2))


def test_vector_segments_are_built_once_per_segment(tmp_path) -> None:
    store = RecordStore(tmp_path)
    january = news(10, datetime(2025, 1, 3, tzinfo=UTC), 20, seed=5)
    ref, first = publish(store, january)
    dense = DenseVectors(store, PLAIN, embedder=FakeEmbedder())
    assert dense.prepare(first)["forecast-news"]["built"] == 1
    again = dense.prepare(first)["forecast-news"]
    assert (again["built"], again["reused"]) == (0, 1)
    february = news(5, datetime(2025, 2, 3, tzinfo=UTC), 20, seed=6)
    _, second = publish(store, february, base=ref)
    report = dense.prepare(second)["forecast-news"]
    assert [entry["status"] for entry in report["segments"]] == ["reused", "built"]


def test_a_running_search_finds_vectors_built_after_it_started(tmp_path) -> None:
    store = RecordStore(tmp_path)
    _, manifest = publish(store, news(8, datetime(2025, 1, 3, tzinfo=UTC), 20, seed=8))
    serving = DenseVectors(store, PLAIN, embedder=FakeEmbedder())
    now = scopes(store, manifest)
    with pytest.raises(EmbeddingUnavailable, match="build them"):
        serving.rank("storm", now)
    DenseVectors(store, PLAIN, embedder=FakeEmbedder()).prepare(manifest)        # another process builds
    assert serving.rank("storm", now)
    assert serving.coverage(now)["dense-qwen3-8b-1024"]["sources"]["forecast-news"]["with_vectors"] == 8


def test_a_sources_vectors_follow_its_chunk_identity(tmp_path, monkeypatch) -> None:
    """Vector segments sit under their Source's chunk identity. News chunks lead with
    the article's own headline, so a new news title function keeps its vectors; another chunk
    title field is other chunk text, so they are built again beside the old ones, which a
    search under the original declaration still finds untouched."""
    store = RecordStore(tmp_path)
    _, manifest = publish(store, news(5, datetime(2025, 1, 3, tzinfo=UTC), 5, seed=4))
    builder = DenseVectors(store, PLAIN, embedder=FakeEmbedder())
    [segment] = store.source_version(manifest.sources["forecast-news"]).segments
    assert builder.prepare(manifest)["forecast-news"]["built"] == 1
    original = vs.segment_dir(store.root, builder.version, segment.identity)
    declared = specs()["forecast-news"]
    monkeypatch.setitem(specs(), "forecast-news", replace(declared, title=lambda record: "Another label"))
    assert builder.prepare(manifest)["forecast-news"]["reused"] == 1
    monkeypatch.setitem(specs(), "forecast-news",
                        replace(declared, shape=replace(declared.shape, title_field="publisher")))
    assert not vs.is_current(store.root, builder.version, segment.identity, builder.fingerprint)
    assert builder.prepare(manifest)["forecast-news"]["built"] == 1
    assert vs.segment_dir(store.root, builder.version, segment.identity) != original
    monkeypatch.setitem(specs(), "forecast-news", declared)
    assert vs.segment_dir(store.root, builder.version, segment.identity) == original
    assert builder.prepare(manifest)["forecast-news"]["reused"] == 1


def test_the_receipt_names_each_sources_chunk_identity(tmp_path) -> None:
    """The dense coverage entry names the chunk identity of each Source it read, so a
    Receipt pins the chunker and projection its vectors came from."""
    store = RecordStore(tmp_path)
    _, manifest = publish(store, news(5, datetime(2025, 1, 3, tzinfo=UTC), 5, seed=4))
    dense = DenseVectors(store, PLAIN, embedder=FakeEmbedder())
    dense.prepare(manifest)
    entry = dense.coverage(scopes(store, manifest))["dense-qwen3-8b-1024"]["sources"]["forecast-news"]
    assert entry["chunks"] == chunk_identity("forecast-news")
