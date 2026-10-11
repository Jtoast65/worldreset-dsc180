"""Reuse vectors another project computed, but only for chunk texts that are exactly ours.

FutureSim published Qwen3-Embedding-8B vectors (4,096-d fp32) of every news chunk it cut, as
the Lance table ``shash42/forecast-news-embeddings`` with columns ``chunk_id, article_id,
chunk_index, title, source, date, content, vector``. Re-embedding its 16.2 M chunks on CPU
would take months, so the news Source reuses them. A vector is only as good as the text it
was computed from, so ``PrecomputedTable`` looks a Record up by its native id and chunk
position and accepts its vectors only when every one of the table's chunk texts equals the
standard chunker's (``chunking.chunk_record``) after whitespace normalisation, chunk for chunk.
Each Record comes back with a status:

- ``matched``: same number of chunks, same texts; the stored vectors, truncated to the
  configured dimension and normalised (``unit_fp16``), become the Record's vectors;
- ``mismatched``: the table has the Record but other chunks (another count, another text);
  no vector is reused, and the Record is a coverage gap;
- ``missing``: the table does not have the Record (or its id is not this Source's).

The table is only read. A full build looks Records up by ``article_id`` in batches, so on
the full table create a scalar index (Lance ``BTREE``) on that column once; a sample table
does not need it.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path

import lance
import numpy as np
import pyarrow as pa

from worldreset.research.chunking import Chunk, normalise
from worldreset.research.embedding.base import (
    MATCHED,
    MISMATCHED,
    MISSING,
    QWEN3_8B,
    RecordVectors,
    unit_fp16,
)

COLUMNS = ("chunk_id", "article_id", "chunk_index", "title", "source", "date", "content", "vector")
NEEDED = ("article_id", "chunk_index", "content", "vector")    # the columns a lookup reads


class PrecomputedTable:
    """Document vectors from a FutureSim-style Lance table, for the Records of one Source.

    ``id_prefix`` turns a Record id into the table's ``article_id``
    (``forecast-news:<id>`` -> ``<id>``). ``model`` names the model that computed the
    stored vectors; queries must be embedded by the same model.
    """

    def __init__(self, path: str | Path, *, model: str = QWEN3_8B, dimension: int = 1024,
                 id_prefix: str = "forecast-news:", batch: int = 1_000) -> None:
        self.path = Path(path)
        self.dataset = lance.dataset(str(self.path))
        missing = [column for column in NEEDED if column not in self.dataset.schema.names]
        if missing:
            raise ValueError(f"{self.path} lacks the columns {missing}; a FutureSim table has {list(COLUMNS)}")
        width = self.dataset.schema.field("vector").type
        if not pa.types.is_fixed_size_list(width) or width.list_size < dimension:
            raise ValueError(f"{self.path}: vector is {width}; fixed-size vectors of at least "
                             f"{dimension} components are needed")
        self.name, self.dimension = model, dimension
        self.id_prefix, self.batch = id_prefix, batch
        self.origin = f"precomputed table {self.path.name}"

    def chunk_vectors(self, items: Sequence[tuple[str, Sequence[Chunk]]]) -> list[RecordVectors]:
        """Each Record's reused vectors, or why it has none (``mismatched``, ``missing``)."""
        rows = self._rows([record_id for record_id, _ in items], vectors=True)
        out = []
        for record_id, chunks in items:
            status = self._status(rows.get(record_id), chunks)
            if status != MATCHED:
                out.append(RecordVectors(status))
                continue
            stored = np.stack([vector for _, _, vector in sorted(rows[record_id], key=lambda row: row[0])])
            out.append(RecordVectors(MATCHED, unit_fp16(stored, self.dimension)))
        return out

    def verify(self, items: Sequence[tuple[str, Sequence[Chunk]]]) -> list[str]:
        """Each Record's status alone, reading chunk texts but no vectors."""
        rows = self._rows([record_id for record_id, _ in items], vectors=False)
        return [self._status(rows.get(record_id), chunks) for record_id, chunks in items]

    @staticmethod
    def _status(rows: list[tuple[int, str, np.ndarray | None]] | None, chunks: Sequence[Chunk]) -> str:
        if not rows:
            return MISSING
        stored = sorted(rows, key=lambda row: row[0])
        if [row[0] for row in stored] != list(range(len(chunks))):
            return MISMATCHED
        same = all(normalise(text) == normalise(chunk.text)
                   for (_, text, _), chunk in zip(stored, chunks, strict=True))
        return MATCHED if same else MISMATCHED

    def _rows(self, record_ids: list[str], *, vectors: bool) -> dict[str, list[tuple[int, str, np.ndarray | None]]]:
        """The table's ``(chunk_index, content, vector)`` rows per Record id."""
        native = {record_id[len(self.id_prefix):]: record_id for record_id in record_ids
                  if record_id.startswith(self.id_prefix)}
        found: dict[str, list[tuple[int, str, np.ndarray | None]]] = {}
        for batch in _batches(sorted(native), self.batch):
            predicate = "article_id IN (" + ",".join("'" + item.replace("'", "''") + "'" for item in batch) + ")"
            columns = ["article_id", "chunk_index", "content"] + (["vector"] if vectors else [])
            table = self.dataset.to_table(columns=columns, filter=predicate)
            matrix = None
            if vectors and table.num_rows:
                column = table.column("vector").combine_chunks()
                matrix = column.flatten().to_numpy(zero_copy_only=False).reshape(len(column), -1)
            for i, (article_id, index, content) in enumerate(zip(
                    table.column("article_id").to_pylist(), table.column("chunk_index").to_pylist(),
                    table.column("content").to_pylist(), strict=True)):
                found.setdefault(native[article_id], []).append(
                    (int(index), content or "", None if matrix is None else matrix[i]))
        return found


def _batches(values: list[str], size: int) -> Iterator[list[str]]:
    for start in range(0, len(values), size):
        yield values[start:start + size]
