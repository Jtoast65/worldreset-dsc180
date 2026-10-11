"""Dense vectors: rank eligible Records by the cosine similarity of their best chunk.

Each Record is cut into chunks by the standard chunker; each chunk has a unit vector stored
in its month's vector segment (``vector_segments.py``). A Record's score is the largest
cosine between the query vector and any of its chunks, and the best chunk's offset in the
projection text is the Candidate's anchor, so the card opens at the passage that matched
even when it shares no word with the query.

How each segment is searched:

- **Exactly**, over the eligible ordinals only, for the segment holding the As-of time and
  for any segment whose eligible chunks are few (at most ``small``) or that has no index.
- **Through its vector index** for a closed segment (``Scope.closed``: its month ended
  before the As-of time's month, so no Record after the As-of time can ever join it) that
  has one. An index is built for a segment with more than ``small`` chunks of which at
  least ``index_min_coverage`` of the Records have vectors. The index is searched with a
  prefilter on the eligible ordinals, never post-filtered, and only proposes Records:
  every proposed Record is then scored exactly, like the others.

These knobs are ``DenseSettings`` (``settings.py``), part of the process's trusted settings.

Exact scores are exact: fp16 vectors and an fp16 query are multiplied in float64, where
every product and partial sum of two unit vectors is representable, so the score does not
depend on the order of summation, the BLAS library or which other rows were read.

Only Records with vectors can be returned. A Record the precomputed table lacks or cut
differently has none; ``coverage`` states how many eligible Records had vectors, and the
service puts it in the Receipt. A whole segment without vectors (never built, or built for
another model or chunker) is a configuration error, not a gap: the search fails with
``EmbeddingUnavailable``, as it does when the embedding server is down, rather than rank
with BM25 alone without saying so.

The cut-off. A dense Retriever has no natural "no match": every Record has some
similarity. It returns at most ``TOP_K`` (1,000) Records per search: each segment's best
1,000 with a positive score, then the best 1,000 of their union, ties broken by Record id.
For exactly searched segments that is the exact top 1,000 of every eligible Record with
vectors. A dense Retriever matches what it returns, so a search's ``total`` counts these
Records, not every Record that resembles the query; in ``news-hybrid`` it counts every BM25
match and at most 1,000 dense ones, and a relevance-ordered cursor pages through the fusion of
BM25's best 1,000 and these. Ranking is deterministic, and each query's vector is
embedded once and kept for the life of the process (as cursors are), so an embedding server
whose answers vary slightly cannot reorder a cursor's pages.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from worldreset.research.chunking import chunk_identity
from worldreset.research.embedding import (
    QWEN3_8B,
    ChunkVectors,
    Embedded,
    Embedder,
    EmbeddingUnavailable,
    PrecomputedTable,
)
from worldreset.research.retrieval import vector_segments as vs
from worldreset.research.retrieval.base import Candidate, Scope
from worldreset.research.retrieval.settings import (
    EMBEDDER_VARIABLE,
    VECTOR_TABLES_VARIABLE,
    RetrievalSettings,
    override_hint,
)

NAME = "dense-qwen3-8b-1024"
TOP_K = 1_000               # Records per search: each segment's best, then the best of their union
BLOCK = 8_192               # rows converted to float64 at a time
MATRICES = 2                # whole-segment vector matrices kept in memory (exact search of a large segment)


def _bm25_hint(source_id: str | None) -> str:
    """How to serve a Source without dense vectors, for errors a developer reads: the trusted
    override, never a silent fall-back."""
    return (f"; without an embedding server, serve {source_id or '<source>'} with exact BM25 through "
            + override_hint(source_id, "exact-bm25"))


class DenseVectors:
    """Cosine similarity of the query to each eligible Record's best chunk.

    ``dimension`` and the model are part of the fingerprint of every vector segment it reads.
    Its query Embedder, its precomputed tables and its knobs come from ``settings``, which a
    factory always passes on (``RetrievalSettings()`` is nothing configured): at build time a
    Source's document vectors come from its table in ``settings.vector_tables``, or else from
    the same Embedder. Tests pass an Embedder or document vectors in directly.
    """

    def __init__(self, store: Any, settings: RetrievalSettings, *, name: str = NAME,
                 model: str = QWEN3_8B, dimension: int = 1024, embedder: Embedder | None = None,
                 documents: ChunkVectors | None = None, top_k: int | None = None) -> None:
        self.store, self.name, self.dimension = store, name, dimension
        self.embedder = embedder if embedder is not None else settings.query_embedder(dimension)
        # Every vector this Retriever compares lives in one model: its query Embedder's when
        # one is configured, else the model it is registered for (a build-only process).
        self.model = self.embedder.name if self.embedder is not None else model
        self.table_model = model          # the model of a precomputed table's vectors
        self.documents = documents
        self.tables: Mapping[str, Path] = settings.vector_tables
        self.top_k = TOP_K if top_k is None else top_k
        self.small = settings.dense.small
        self.ann_probes = settings.dense.ann_probes
        self.index_min_chunks = settings.dense.index_min_chunks
        self.index_min_coverage = settings.dense.index_min_coverage
        self.fingerprint = vs.fingerprint(name, self.model, dimension)
        self.version = vs.version_of(name, self.fingerprint)
        self._segments: dict[tuple[str, str, str], vs.VectorSegment] = {}
        self._matrices: OrderedDict[tuple[str, str, str], np.ndarray] = OrderedDict()
        self._queries: dict[str, np.ndarray] = {}
        self._lock = threading.Lock()

    # --- build -----------------------------------------------------------------------------

    def prepare(self, manifest: Any) -> dict[str, Any]:
        """Build every missing vector segment of the manifest's Source versions; reuse the
        rest, adding an index to one that the index policy now qualifies."""
        report = {}
        policy = {"min_chunks": self.index_min_chunks, "min_coverage": self.index_min_coverage}
        for source_id, ref in sorted(manifest.sources.items()):
            documents = None
            entries = []
            for segment in self.store.source_version(ref).segments:
                entry: dict[str, Any] = {"month": segment.month, "digest": segment.digest}
                root, identity = self.store.root, segment.identity
                if vs.is_current(root, self.version, identity, self.fingerprint):
                    meta = vs.read_meta(root, self.version, identity)
                    if meta["index"] is None and vs.wants_index(meta, **policy):
                        entries.append(entry | {"status": "indexed",
                                                "index": vs.add_index(root, self.version, identity)})
                    else:
                        entries.append(entry | {"status": "reused"})
                    continue
                documents = documents or self.documents_for(source_id)
                counts = vs.build(root, self.version, identity, self.store.segment_records(segment), documents,
                                  name=self.name, model=self.model, dimension=self.dimension, **policy)
                entries.append(entry | {"status": "built", **counts})
            with self._lock:
                self._segments.clear()                   # changed segments are read afresh
            report[source_id] = {"version_id": ref.version_id, "vectors": self.version,
                                 **{status: sum(entry["status"] == status for entry in entries)
                                    for status in ("built", "indexed", "reused")},
                                 "segments": entries}
        return report

    def documents_for(self, source_id: str) -> ChunkVectors:
        """Where a Source's document vectors come from: what was passed in, its precomputed
        table, or the query Embedder itself."""
        if self.documents is not None:
            return self.documents
        if source_id in self.tables:
            return PrecomputedTable(self.tables[source_id], model=self.table_model, dimension=self.dimension,
                                    id_prefix=f"{source_id}:")
        if self.embedder is not None:
            return Embedded(self.embedder)
        raise ValueError(f"no document vectors for {source_id}: set {EMBEDDER_VARIABLE}, or "
                         f"{VECTOR_TABLES_VARIABLE} to reuse a precomputed table" + _bm25_hint(source_id))

    # --- search ----------------------------------------------------------------------------

    def rank(self, query: str, scopes: Sequence[Scope]) -> list[Candidate]:
        if not scopes:
            return []
        target = self._query(query)
        ranked = []
        for scope in scopes:
            segment = self._segment(scope)
            if segment is None:
                raise EmbeddingUnavailable(
                    f"no vectors for {scope.source_id} {scope.segment.month} under {self.version} "
                    f"(model {self.model}); build them first: publication builds them when "
                    "WORLDRESET_EMBEDDER or WORLDRESET_VECTOR_TABLES is set" + _bm25_hint(scope.source_id))
            ranked += self._rank_segment(scope, segment, target)
        ranked.sort(key=lambda candidate: (-candidate.score, candidate.record_id))
        return ranked[:self.top_k]

    def coverage(self, scopes: Sequence[Scope]) -> dict[str, Any]:
        """What the Receipt says about this ranking, per Source: how many eligible Records had
        vectors (only those can be returned), how many segments were searched through a
        vector index (an approximate proposal), and how many had no vector segment built
        (a search with such a segment fails, so a Receipt always shows 0). ``chunks`` names the
        Source's chunk identity, so the Receipt pins the chunker and projection its vectors came
        from; it comes from code alone, never from Records."""
        sources: dict[str, dict[str, Any]] = {}
        for scope in scopes:
            entry = sources.setdefault(scope.source_id, {"chunks": chunk_identity(scope.source_id),
                                                         "eligible": 0, "with_vectors": 0, "segments": 0,
                                                         "by_index": 0, "not_built": 0})
            entry["eligible"] += len(scope.eligible)
            entry["segments"] += 1
            segment = self._segment(scope)
            if segment is None:
                entry["not_built"] += 1
                continue
            eligible = scope.eligible[segment.has_vectors[scope.eligible]]
            entry["with_vectors"] += len(eligible)
            entry["by_index"] += self._by_index(scope, segment, eligible)
        return {self.name: {"model": self.model, "dimension": self.dimension, "top_k": self.top_k,
                            "vectors": self.version, "sources": dict(sorted(sources.items()))}}

    def _by_index(self, scope: Scope, segment: vs.VectorSegment, eligible: np.ndarray) -> bool:
        """Whether this segment is searched through its vector index: only a closed segment
        (never the As-of month's) that has one, and only for more eligible chunks than ``small``."""
        if not (scope.closed and segment.indexed):
            return False
        if scope.n_visible != segment.record_count:
            raise RuntimeError(f"segment {scope.segment.month} of {scope.source_id} is closed but not fully visible")
        rows = int((segment.starts[eligible + 1] - segment.starts[eligible]).sum())
        return rows > self.small

    def _rank_segment(self, scope: Scope, segment: vs.VectorSegment, target: np.ndarray) -> list[Candidate]:
        """This segment's best ``top_k`` eligible Records with a positive score."""
        eligible = scope.eligible[segment.has_vectors[scope.eligible]]
        if not len(eligible):
            return []
        if self._by_index(scope, segment, eligible):
            whole = len(eligible) == segment.covered
            eligible = segment.nearest(target, None if whole else eligible, 2 * self.top_k, self.ann_probes)
        rows, owners = segment.rows(eligible)
        scores = self._scores(segment, rows, target)
        # Each Record's best chunk: highest score, then its earliest chunk.
        order = np.lexsort((rows, -scores, owners))
        best = order[np.concatenate([[True], owners[order][1:] != owners[order][:-1]])]
        best = best[scores[best] > 0]
        if len(best) > self.top_k:                       # keep the top_k, with every tie at the edge
            edge = np.partition(scores[best], len(best) - self.top_k)[len(best) - self.top_k]
            best = best[scores[best] >= edge]
        ids = scope.index.record_ids
        kept = sorted(best.tolist(), key=lambda i: (-scores[i], ids[owners[i]]))[:self.top_k]
        return [Candidate(scope.index, int(owners[i]), float(scores[i]), int(segment.offsets[rows[i]]))
                for i in kept]

    def _scores(self, segment: vs.VectorSegment, rows: np.ndarray, target: np.ndarray) -> np.ndarray:
        """Exact cosine of each chunk row with the query (see the module docstring)."""
        if len(rows) <= self.small:
            vectors = segment.take(rows)
        else:
            vectors = self._matrix(segment)[rows]
        query = target.astype(np.float64)
        out = np.empty(len(rows), np.float64)
        for start in range(0, len(rows), BLOCK):
            out[start:start + BLOCK] = vectors[start:start + BLOCK].astype(np.float64) @ query
        return out

    def _matrix(self, segment: vs.VectorSegment) -> np.ndarray:
        with self._lock:
            if segment.identity in self._matrices:
                self._matrices.move_to_end(segment.identity)
                return self._matrices[segment.identity]
        matrix = segment.matrix()
        with self._lock:
            self._matrices[segment.identity] = matrix
            while len(self._matrices) > MATRICES:
                self._matrices.popitem(last=False)
        return matrix

    def _segment(self, scope: Scope) -> vs.VectorSegment | None:
        """The stored vector segment of a Scope's segment, or None when it is not built. A
        missing one is looked for again on the next search, so vectors built after the
        service started (a new month) are found without a restart."""
        identity = scope.segment.identity
        with self._lock:
            segment = self._segments.get(identity)
            if segment is None:
                segment = vs.load(self.store.root, self.version, identity, self.fingerprint)
                if segment is not None:
                    self._segments[identity] = segment
        if segment is not None and segment.record_count != len(scope.index.record_ids):
            raise RuntimeError(f"vector segment {identity[1]} of {identity[0]} and its base index disagree")
        return segment

    def _query(self, query: str) -> np.ndarray:
        """The query's vector, embedded once and kept for the life of the process, so every
        page of a cursor is ranked with the same vector. A vector that is not finite and of
        unit length is refused: it would silently score every Record zero."""
        with self._lock:
            if query in self._queries:
                return self._queries[query]
        if self.embedder is None:
            raise EmbeddingUnavailable(f"{self.name} needs a query Embedder: set {EMBEDDER_VARIABLE}"
                                       + _bm25_hint(None))
        vector = np.asarray(self.embedder.embed_query(query), np.float16)
        norm = float(np.linalg.norm(vector.astype(np.float64))) if vector.shape == (self.dimension,) else 0.0
        if not abs(norm - 1) < 1e-2:            # also catches NaN, inf and a zero vector
            raise EmbeddingUnavailable(f"the query vector has shape {vector.shape} and norm {norm}; "
                                       f"a unit vector of {self.dimension} components is needed")
        with self._lock:
            return self._queries.setdefault(query, vector)     # the first answer wins, for every thread
