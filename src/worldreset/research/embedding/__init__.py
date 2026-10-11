"""Embedders turn texts into vectors for dense Retrievers.

- ``base.py``: the ``Embedder`` protocol (``name``, ``dimension``, ``embed_documents``,
  ``embed_query``), ``ChunkVectors`` (where a vector segment's document vectors come from),
  ``Embedded`` (document vectors from an Embedder) and ``unit_fp16`` (MRL truncation, unit
  length, fp16), and ``EmbeddingUnavailable``.
- ``fake.py``: ``FakeEmbedder``, a deterministic hashed bag of words for tests and offline builds.
- ``http.py``: ``HttpEmbedder``, an OpenAI-compatible ``POST /v1/embeddings`` client.
- ``precomputed.py``: ``PrecomputedTable``, vectors reused from a FutureSim-style Lance table
  after checking that its chunk texts are ours.

Query vectors always come from an Embedder; document vectors come from an Embedder or a
precomputed table. Which ones a deployment uses is trusted configuration, part of the
``RetrievalSettings`` a process reads once at its edge (``research/retrieval/settings.py``,
from ``WORLDRESET_EMBEDDER``, ``WORLDRESET_EMBEDDING_MODEL`` and ``WORLDRESET_VECTOR_TABLES``
or the scripts' flags); nothing here reads the environment.
"""

from __future__ import annotations

from worldreset.research.embedding.base import (
    EMBEDDED,
    MATCHED,
    MISMATCHED,
    MISSING,
    PRECISION,
    QWEN3_8B,
    WITH_VECTORS,
    ChunkVectors,
    Embedded,
    Embedder,
    EmbeddingUnavailable,
    RecordVectors,
    unit_fp16,
)
from worldreset.research.embedding.fake import FakeEmbedder
from worldreset.research.embedding.http import QWEN3_QUERY_PREFIX, HttpEmbedder
from worldreset.research.embedding.precomputed import PrecomputedTable

__all__ = ["EMBEDDED", "MATCHED", "MISMATCHED", "MISSING", "PRECISION", "QWEN3_8B", "QWEN3_QUERY_PREFIX",
           "WITH_VECTORS", "ChunkVectors", "Embedded", "Embedder", "EmbeddingUnavailable", "FakeEmbedder",
           "HttpEmbedder", "PrecomputedTable", "RecordVectors", "unit_fp16"]

