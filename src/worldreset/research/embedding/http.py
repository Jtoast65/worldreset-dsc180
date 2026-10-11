"""An Embedder that calls an OpenAI-compatible embedding server (``POST /v1/embeddings``).

Two servers are expected to host Qwen3-Embedding-8B for WorldReset: llama.cpp's
``llama-server`` with a GGUF on CPU, as its model card shows
(``llama-server -m <model>.gguf --embedding --pooling last -ub 8192``), and vLLM
(``vllm serve Qwen/Qwen3-Embedding-8B --task embed``) when a GPU is free. Both answer the
same request: ``{"model": ..., "input": [texts]}`` returns ``{"data": [{"index", "embedding"}]}``.

The client truncates every vector to ``dimension`` (MRL) and normalises it to unit length
(``unit_fp16``), so the server may return the model's full 4,096 components. Queries are
prefixed with the model's retrieval instruction; documents are sent as they are, as the
Qwen3-Embedding model card prescribes. A server that cannot be reached, times out or answers
with an error raises ``EmbeddingUnavailable``; nothing falls back silently.

Documents are sent one per request by default (``batch_size=1``). A GPU server may compute a
text's vector slightly differently depending on what else is in its batch, and a document's
vector must depend on that document alone, or Records published after the As-of time could
change the vectors of earlier Records in the same month. Raise ``batch_size`` only for a
server whose vectors are checked to be the same alone and in a batch.

The ``name`` is what the client asks for, not proof of what the server runs: llama.cpp
answers with whatever model it loaded. Maintainer tooling compares a server's vectors with a
precomputed table's before the two are used together.
"""

from __future__ import annotations

from collections.abc import Sequence

import httpx
import numpy as np

from worldreset.research.embedding.base import QWEN3_8B, EmbeddingUnavailable, unit_fp16

# The Qwen3-Embedding model card's format and its example task for web-search retrieval.
QWEN3_QUERY_PREFIX = ("Instruct: Given a web search query, retrieve relevant passages that "
                      "answer the query\nQuery:")


class HttpEmbedder:
    """Vectors from an embedding server. ``base_url`` is the server root or its ``/v1`` URL,
    e.g. ``http://127.0.0.1:8080/v1``; ``model`` is sent with each request and names the
    vectors (a llama.cpp server answers whatever its one model is; vLLM checks the name)."""

    def __init__(self, base_url: str, *, model: str = QWEN3_8B, dimension: int = 1024,
                 query_prefix: str = QWEN3_QUERY_PREFIX, batch_size: int = 1, timeout: float = 120.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        root = base_url.rstrip("/")
        self.url = root + ("/embeddings" if root.endswith("/v1") else "/v1/embeddings")
        self.name, self.dimension = model, dimension
        self.query_prefix, self.batch_size = query_prefix, batch_size
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        """Documents in fixed-size batches, in order."""
        if not texts:
            return np.empty((0, self.dimension), np.float16)
        return np.concatenate([self._embed(list(texts[start:start + self.batch_size]))
                               for start in range(0, len(texts), self.batch_size)])

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([self.query_prefix + text])[0]

    def _embed(self, inputs: list[str]) -> np.ndarray:
        try:
            response = self._client.post(self.url, json={"model": self.name, "input": inputs,
                                                         "encoding_format": "float"})
        except httpx.HTTPError as error:
            raise EmbeddingUnavailable(f"the embedding service at {self.url} is unreachable "
                                       f"({type(error).__name__}: {error})") from error
        if response.status_code != 200:
            raise EmbeddingUnavailable(f"the embedding service at {self.url} answered HTTP "
                                       f"{response.status_code}: {response.text[:200]}")
        try:
            data = sorted(response.json()["data"], key=lambda item: item["index"])
            indices = [item["index"] for item in data]
            matrix = np.array([item["embedding"] for item in data], dtype=np.float64)
        except (ValueError, KeyError, TypeError) as error:
            raise EmbeddingUnavailable(f"the embedding service at {self.url} sent an unreadable "
                                       f"answer ({type(error).__name__}: {error})") from error
        if indices != list(range(len(inputs))):
            raise EmbeddingUnavailable(f"the embedding service at {self.url} answered for inputs "
                                       f"{indices[:10]}, not one vector for each of {len(inputs)} inputs")
        if matrix.ndim != 2 or matrix.shape[1] < self.dimension or not np.isfinite(matrix).all():
            raise EmbeddingUnavailable(
                f"the embedding service at {self.url} returned vectors of shape {matrix.shape}"
                f"{'' if np.isfinite(matrix).all() else ' with non-finite values'}; "
                f"{self.dimension} finite components each are needed")
        return unit_fp16(matrix, self.dimension)
