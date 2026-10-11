"""What every Embedder and every source of document vectors has in common.

Vectors in WorldReset are always unit length (L2-normalised), stored as fp16 and truncated
to the configured dimension first. Qwen3-Embedding is trained with Matryoshka
Representation Learning (MRL), so its first 1,024 of 4,096 components are themselves an
embedding; truncating and re-normalising keeps cosine similarity meaningful. ``unit_fp16``
is the one place that does this, for vectors from a server and from a precomputed table alike.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from worldreset.research.chunking import Chunk

QWEN3_8B = "Qwen/Qwen3-Embedding-8B"
PRECISION = "fp16"
# Statuses of one Record's vectors. The first two come with vectors.
EMBEDDED = "embedded"        # computed now by an Embedder from our chunk texts
MATCHED = "matched"          # reused from a precomputed table whose chunk texts equal ours
MISMATCHED = "mismatched"    # the table has the Record, with other chunk texts: no vector reused
MISSING = "missing"          # the table does not have the Record
WITH_VECTORS = frozenset({EMBEDDED, MATCHED})


class EmbeddingUnavailable(RuntimeError):
    """Vectors a search needs are unavailable: the embedding service cannot be reached or
    gave an unusable answer, or a segment's vectors are not built for this model.

    The search fails with this; it never falls back to another Retriever, so a run never
    changes its ranking without saying so.
    """


class Embedder(Protocol):
    """Turns texts into vectors: documents at build time, queries at search time.

    ``name`` identifies the model the vectors live in: a query vector can only be compared
    with document vectors of the same ``name`` and ``dimension``.
    """

    name: str
    dimension: int

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        """``(len(texts), dimension)`` fp16 unit vectors, one per text, in order. A text's
        vector must not depend on the other texts of the call."""
        ...

    def embed_query(self, text: str) -> np.ndarray:
        """``(dimension,)`` fp16 unit vector of a search query (with the model's query
        instruction, when it has one)."""
        ...


@dataclass(frozen=True)
class RecordVectors:
    """The vectors of one Record's chunks, one row per chunk, or why it has none."""

    status: str                        # EMBEDDED, MATCHED, MISMATCHED or MISSING
    vectors: np.ndarray | None = None  # (chunks, dimension) fp16 unit rows when status has vectors


class ChunkVectors(Protocol):
    """Where a vector segment's document vectors come from (used at build time only).

    Two kinds: ``Embedded`` asks an Embedder for each chunk text; ``PrecomputedTable``
    reuses vectors another project computed, after checking that its chunk texts are ours.
    """

    name: str          # the model of the vectors, as Embedder.name
    dimension: int
    origin: str        # where the vectors come from, recorded with each vector segment

    def chunk_vectors(self, items: Sequence[tuple[str, Sequence[Chunk]]]) -> list[RecordVectors]:
        """For each ``(record_id, chunks)``, that Record's vectors or the reason it has none."""
        ...


class Embedded:
    """Document vectors computed by an Embedder from the chunk texts themselves."""

    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder
        self.name, self.dimension = embedder.name, embedder.dimension
        self.origin = f"embedder {embedder.name}"

    def chunk_vectors(self, items: Sequence[tuple[str, Sequence[Chunk]]]) -> list[RecordVectors]:
        texts = [chunk.text for _, chunks in items for chunk in chunks]
        matrix = self.embedder.embed_documents(texts) if texts else np.empty((0, self.dimension), np.float16)
        out, row = [], 0
        for _, chunks in items:
            out.append(RecordVectors(EMBEDDED, matrix[row:row + len(chunks)]))
            row += len(chunks)
        return out


def unit_fp16(vectors: np.ndarray, dimension: int) -> np.ndarray:
    """Rows truncated to their first ``dimension`` components (MRL), scaled to unit length,
    then stored as fp16. An all-zero row stays zero. Accepts one vector or a matrix."""
    matrix = np.asarray(vectors, dtype=np.float64)
    if matrix.shape[-1] < dimension:
        raise ValueError(f"vectors have {matrix.shape[-1]} components; {dimension} are needed")
    matrix = matrix[..., :dimension]
    norms = np.linalg.norm(matrix, axis=-1, keepdims=True)
    return (matrix / np.where(norms > 0, norms, 1.0)).astype(np.float16)
