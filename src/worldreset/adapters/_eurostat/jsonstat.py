"""Eurostat's dissemination API answers in JSON-stat 2.0: one reader for both Eurostat Sources.

An answer lists its dimensions (``id``, ``size``), each dimension's codes in order with their
labels, and the values and status flags by flat index (row-major over the dimensions). Missing
cells are simply absent. ``extension.description`` is the dataset's own description, where
Eurostat announces corrections of first-release data.
"""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class JsonStat:
    dimensions: tuple[str, ...]
    codes: dict[str, list[str]]                   # dimension -> its codes, in the answer's order
    labels: dict[str, dict[str, str]]             # dimension -> code -> label
    # codes in dimension order -> (value, status flag); a flagged cell may have no value.
    cells: dict[tuple[str, ...], tuple[float | None, str | None]]
    description: str                              # HTML; "" when the answer carries none


def read_jsonstat(body: bytes) -> JsonStat:
    """Decode one answer; a body that is not JSON-stat raises (KeyError, ValueError)."""
    data = json.loads(body)
    ids, sizes = data["id"], data["size"]
    codes: dict[str, list[str]] = {}
    for name, size in zip(ids, sizes, strict=True):
        index = data["dimension"][name]["category"]["index"]
        ordered = sorted(index, key=index.get) if isinstance(index, dict) else list(index)
        if len(ordered) != size:
            raise ValueError(f"dimension {name} has {len(ordered)} codes, size {size}")
        codes[name] = ordered
    labels = {name: dict(data["dimension"][name]["category"].get("label") or {}) for name in ids}
    values, status = data.get("value") or {}, data.get("status") or {}
    cells: dict[tuple[str, ...], tuple[float | None, str | None]] = {}
    for flat in {*values, *status}:
        index, key = int(flat), []
        for name, size in zip(reversed(ids), reversed(sizes), strict=True):
            key.append(codes[name][index % size])
            index //= size
        value = values.get(flat)
        cells[tuple(reversed(key))] = (None if value is None else float(value), status.get(flat))
    return JsonStat(tuple(ids), codes, labels, cells,
                    (data.get("extension") or {}).get("description") or "")
