"""A deterministic stand-in Embedder for tests and offline builds."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence

import numpy as np

from worldreset.research.embedding.base import unit_fp16


class FakeEmbedder:
    """A signed hashed bag of words: each word adds +1 or -1 to one of ``dimension``
    components chosen by its hash. Texts sharing words get a positive cosine, so tests can
    reason about rankings, and every vector depends on its own text alone, as a real
    embedding's does. It knows no meaning: "storm" and "hurricane" are unrelated here."""

    name = "fake-hashed-words-v1"

    def __init__(self, dimension: int = 1024) -> None:
        self.dimension = dimension

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, self.dimension), np.float16)
        return unit_fp16(np.stack([self._counts(text) for text in texts]), self.dimension)

    def embed_query(self, text: str) -> np.ndarray:
        return unit_fp16(self._counts(text), self.dimension)

    def _counts(self, text: str) -> np.ndarray:
        out = np.zeros(self.dimension)
        for word in re.findall(r"\w+", text.casefold()):
            digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
            out[int.from_bytes(digest[:4], "big") % self.dimension] += 1.0 if digest[4] & 1 else -1.0
        return out
