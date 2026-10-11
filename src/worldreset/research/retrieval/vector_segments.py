"""Vector segments: one month segment's chunk vectors for a dense Retriever.

Like the base index, a vector segment is built from one month segment's Records
alone and keyed by the segment's identity (Source, month, content digest), so Source
versions that share a segment share its vectors, and publishing a new month embeds only that
month. Its local ordinals are the segment's rows.

Layout under the store root::

    indexes/<dense version>/<source>/chunks-<chunk identity>/segments/<YYYY-MM>/<digest>/
        chunks.lance    one row per chunk of each Record that has vectors, sorted by
                        (ordinal, chunk): ``chunk`` (the row number), ``ordinal`` (the Record's
                        local ordinal), ``offset`` (the chunk's anchor in the projection text) and
                        ``vector`` (fp16, the Retriever's dimension); plus, when enough Records
                        have vectors (``min_coverage``) and there are enough rows
                        (``min_chunks``), an IVF_SQ cosine index inside the dataset
        coverage.json   the Records without vectors: ordinal, Record id and why
        meta.json       identity, fingerprint, model, counts and index; written last

``<dense version>`` is the Retriever's name followed by its fingerprint, a digest of
everything that shapes its vectors besides the Records and their Source (layout, Retriever,
model, dimension, precision), e.g. ``dense-qwen3-8b-1024-3f0c9a1b2d4e5f60``. ``<chunk
identity>`` is what shapes one Source's chunk texts (``chunking.chunk_identity``: the chunker,
the Source's projection text and where its chunk titles come from). Vectors of
another model, chunker, payload shape or chunk title therefore live in another directory:
building them never touches these, a change to one Source's chunks rebuilds only that
Source's vectors, and a search only ever opens the directory of its own identities.

The index is IVF_SQ (8-bit scalar quantisation of the vectors in each inverted list): of
what pylance 12 builds for cosine (IVF_FLAT, IVF_SQ, IVF_PQ, IVF_RQ, IVF_HNSW_SQ,
IVF_HNSW_PQ) it had the best recall for its size and build time on a month-sized test. It
only proposes Records; their scores are always computed exactly from fp16 vectors.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import lance
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from worldreset.research.chunking import CHUNKER_VERSION, chunk_identity, chunk_record
from worldreset.research.embedding import PRECISION, WITH_VECTORS, ChunkVectors

LAYOUT = "vector-segments-v2"     # v2: each Source's segments sit under its chunk identity
INDEX_TYPE, METRIC = "IVF_SQ", "cosine"
NO_TEXT = "no text"          # a Record without title or text has no chunk to embed
BATCH = 512                  # Records whose chunks are fetched or embedded per call

Identity = tuple[str, str, str]


def fingerprint(name: str, model: str, dimension: int) -> str:
    """Everything that shapes a dense Retriever's vectors besides the Records and their Source;
    what shapes one Source's chunks is its chunk identity, in the path (``segment_dir``)."""
    body = json.dumps({"layout": LAYOUT, "retriever": name, "model": model, "dimension": dimension,
                       "precision": PRECISION}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def version_of(name: str, fingerprint: str) -> str:
    """The directory of a dense Retriever's vector segments under ``indexes/``."""
    return f"{name}-{fingerprint}"


def segment_dir(root: Path, version: str, identity: Identity) -> Path:
    source_id, month, digest = identity
    chunks = f"chunks-{chunk_identity(source_id)}"
    return Path(root) / "indexes" / version / source_id / chunks / "segments" / month / digest


def read_meta(root: Path, version: str, identity: Identity) -> dict[str, Any] | None:
    path = segment_dir(root, version, identity) / "meta.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def is_current(root: Path, version: str, identity: Identity, expected: str) -> bool:
    """Whether a complete vector segment with this fingerprint and chunk identity is stored."""
    meta = read_meta(root, version, identity)
    return (meta is not None and meta.get("fingerprint") == expected
            and meta.get("chunk_identity") == chunk_identity(identity[0])
            and (meta.get("source_id"), meta.get("month"), meta.get("digest")) == tuple(identity))


def wants_index(meta: dict[str, Any], *, min_chunks: int, min_coverage: float) -> bool:
    """Whether a segment with these counts should have a vector index."""
    covered = meta["with_vectors"] / meta["records"] if meta["records"] else 0.0
    return covered >= min_coverage and meta["chunks"] >= max(min_chunks, 1)


def build(root: Path, version: str, identity: Identity, records: list[Any], documents: ChunkVectors, *,
          name: str, model: str, dimension: int, min_chunks: int, min_coverage: float) -> dict[str, Any]:
    """Chunk one segment's Records (in local ordinal order), get their vectors from
    ``documents``, and store the vector segment. Returns its counts for the build report."""
    if documents.name != model or documents.dimension != dimension:
        raise ValueError(f"{identity[0]}: document vectors are {documents.name} ({documents.dimension}-d) but "
                         f"this Retriever compares them with {model} ({dimension}-d) query vectors")
    ordinals, offsets, vectors, without, statuses = [], [], [], [], {}
    for start in range(0, len(records), BATCH):
        batch = records[start:start + BATCH]
        chunked = [(ordinal, record, chunk_record(record)) for ordinal, record in enumerate(batch, start)]
        for ordinal, record, _ in (item for item in chunked if not item[2]):
            without.append([ordinal, record.record_id, NO_TEXT])
            statuses[NO_TEXT] = statuses.get(NO_TEXT, 0) + 1
        embeddable = [item for item in chunked if item[2]]
        found = documents.chunk_vectors([(record.record_id, chunks) for _, record, chunks in embeddable])
        for (ordinal, record, chunks), result in zip(embeddable, found, strict=True):
            statuses[result.status] = statuses.get(result.status, 0) + 1
            if result.status not in WITH_VECTORS:
                without.append([ordinal, record.record_id, result.status])
                continue
            if result.vectors is None or result.vectors.shape != (len(chunks), dimension):
                raise ValueError(f"{record.record_id}: expected {len(chunks)} vectors of {dimension} components")
            norms = np.linalg.norm(result.vectors.astype(np.float64), axis=1)
            if not np.all((np.abs(norms - 1) < 1e-2) | (norms == 0)):
                # Cosine is the dot product of unit vectors, and exact scoring relies on it.
                raise ValueError(f"{record.record_id}: vectors must have unit length (see unit_fp16)")
            ordinals.extend([ordinal] * len(chunks))
            offsets.extend(chunk.start for chunk in chunks)
            vectors.append(result.vectors.astype(np.float16))
    matrix = np.concatenate(vectors) if vectors else np.empty((0, dimension), np.float16)
    table = pa.table({
        "chunk": pa.array(np.arange(len(matrix), dtype=np.int32)),
        "ordinal": pa.array(np.array(ordinals, np.int32)),
        "offset": pa.array(np.array(offsets, np.int64)),
        "vector": pa.FixedSizeListArray.from_arrays(pa.array(matrix.reshape(-1), pa.float16()), dimension)})

    directory = segment_dir(root, version, identity)
    directory.parent.mkdir(parents=True, exist_ok=True)
    temporary = directory.with_name(f".{directory.name}.{uuid4().hex}.tmp")
    temporary.mkdir()
    lance.write_dataset(table, str(temporary / "chunks.lance"))
    (temporary / "coverage.json").write_text(json.dumps({"without_vectors": sorted(without)}), encoding="utf-8")
    source_id, month, digest = identity
    counts = {"records": len(records), "with_vectors": len(records) - len(without), "chunks": len(matrix),
              "statuses": dict(sorted(statuses.items())), "index": None}
    if wants_index(counts, min_chunks=min_chunks, min_coverage=min_coverage):
        counts["index"] = _create_index(temporary / "chunks.lance")
    meta = {"layout": LAYOUT, "fingerprint": fingerprint(name, model, dimension), "retriever": name,
            "model": model, "dimension": dimension, "precision": PRECISION, "chunker": CHUNKER_VERSION,
            "chunk_identity": chunk_identity(source_id), "source_id": source_id, "month": month,
            "digest": digest, "vectors_from": documents.origin, **counts}
    (temporary / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    try:
        temporary.rename(directory)                # a vector segment path only holds a complete one
    except OSError:
        if not (directory / "meta.json").exists():
            raise
        shutil.rmtree(temporary)                   # a concurrent build of the same vectors finished first
    return counts


def add_index(root: Path, version: str, identity: Identity) -> dict[str, Any]:
    """Give a stored vector segment the index a changed policy now asks for. Its vectors and
    every search result without the index stay as they were; a search started earlier keeps
    reading the dataset version it opened."""
    directory = segment_dir(root, version, identity)
    index = _create_index(directory / "chunks.lance")
    meta = {**read_meta(root, version, identity), "index": index}
    temporary = directory / f".meta.{uuid4().hex}.tmp"
    temporary.write_text(json.dumps(meta), encoding="utf-8")
    os.replace(temporary, directory / "meta.json")
    return index


def _create_index(path: Path) -> dict[str, Any]:
    dataset = lance.dataset(str(path))
    dataset.create_index("vector", INDEX_TYPE, metric=METRIC, replace=True)
    stats = lance.dataset(str(path)).stats.index_stats("vector_idx")
    return {"type": INDEX_TYPE, "metric": METRIC, "partitions": stats.get("indices", [{}])[0].get("num_partitions")}


@dataclass(eq=False)
class VectorSegment:
    """One stored vector segment, as a search reads it."""

    identity: Identity
    record_count: int
    dataset: Any                 # the chunks.lance dataset, or None when no Record has vectors
    starts: np.ndarray           # chunk rows of ordinal o are starts[o]:starts[o + 1]
    offsets: np.ndarray          # the projection offset (anchor) of each chunk row
    indexed: bool

    @property
    def has_vectors(self) -> np.ndarray:
        """Per local ordinal: whether the Record has vectors."""
        return self.starts[1:] > self.starts[:-1]

    @property
    def covered(self) -> int:
        return int(self.has_vectors.sum())

    def rows(self, ordinals: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The chunk rows of these ordinals (sorted ascending) and the ordinal of each row."""
        ordinals = np.asarray(ordinals, np.int64)
        first, lengths = self.starts[ordinals], self.starts[ordinals + 1] - self.starts[ordinals]
        total = int(lengths.sum())
        shift = np.repeat(first - np.concatenate([[0], np.cumsum(lengths)[:-1]]), lengths)
        return shift + np.arange(total, dtype=np.int64), np.repeat(ordinals, lengths)

    def take(self, rows: np.ndarray) -> np.ndarray:
        """The fp16 vectors of some chunk rows, in order, read from the dataset."""
        if not len(rows):
            return np.empty((0, self._dimension()), np.float16)
        return _matrix(self.dataset.take(rows.tolist(), columns=["vector"]).column("vector"))

    def matrix(self) -> np.ndarray:
        """Every chunk vector of the segment (fp16), read in one scan."""
        return _matrix(self.dataset.to_table(columns=["vector"]).column("vector"))

    def nearest(self, query: np.ndarray, ordinals: np.ndarray | None, k: int, probes: int) -> np.ndarray:
        """Ordinals the vector index proposes: the owners of about the ``k`` nearest chunks,
        searching only rows whose ordinal is in ``ordinals`` (all rows when None). The
        filter is applied before the search (``prefilter``), never to its results."""
        options: dict[str, Any] = {}
        if ordinals is not None:
            options = {"filter": pc.field("ordinal").isin(pa.array(ordinals.astype(np.int32))), "prefilter": True}
        table = self.dataset.to_table(
            columns=["ordinal"], disable_scoring_autoprojection=True,
            nearest={"column": "vector", "q": query, "k": k, "minimum_nprobes": probes}, **options)
        return np.unique(table.column("ordinal").to_numpy().astype(np.int64))

    def _dimension(self) -> int:
        return self.dataset.schema.field("vector").type.list_size


def load(root: Path, version: str, identity: Identity, expected: str) -> VectorSegment | None:
    """The stored vector segment, or None when it is missing or stale."""
    if not is_current(root, version, identity, expected):
        return None
    directory = segment_dir(root, version, identity)
    meta = read_meta(root, version, identity)
    dataset = lance.dataset(str(directory / "chunks.lance"))
    columns = dataset.to_table(columns=["ordinal", "offset"])
    ordinals = columns.column("ordinal").to_numpy().astype(np.int64)
    starts = np.searchsorted(ordinals, np.arange(meta["records"] + 1), side="left").astype(np.int64)
    return VectorSegment(tuple(identity), meta["records"], dataset if len(ordinals) else None, starts,
                         columns.column("offset").to_numpy().astype(np.int64), meta["index"] is not None)


def without_vectors(root: Path, version: str, identity: Identity) -> list[list[Any]]:
    """The coverage sidecar: ``[ordinal, record_id, reason]`` per Record without vectors."""
    path = segment_dir(root, version, identity) / "coverage.json"
    return json.loads(path.read_text(encoding="utf-8"))["without_vectors"]


def _matrix(column: pa.ChunkedArray) -> np.ndarray:
    values = column.combine_chunks()
    return values.flatten().to_numpy(zero_copy_only=False).reshape(len(values), values.type.list_size)
