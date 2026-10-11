"""The versions of each business object in one Source version, across its month segments.

A Record's ``logical_key`` names its business object; Records sharing it are versions of
that object (vintages, revisions, amendments) and can fall in different months. What relates
them cannot live in one segment's index, so it is computed per Source version from three
fields of every segment's rows (``RecordStore.segment_versions``) and stored once per set of
segments: Source versions that hold the same segments share the file.

For every business object with more than one Record it lists each version as
``(month, local ordinal, available_at µs, superseded µs)`` in ordinal order. ``superseded``
is the earliest ``available_at`` of a strictly higher native version (NEVER when none
exists). It encodes a later version's time, so it is used only as a filter against the
As-of time and never returned. A Record alone in its business object is left out, so a
Source without versions, such as news, stores an empty mapping.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np

from worldreset.research.lexical_index import INDEX_VERSION, NEVER, micros
from worldreset.storage.record_store import Segment

Version = tuple[str, int, int, int]      # (month, local ordinal, available_at µs, superseded µs)


def content_key(segments: Sequence[Segment]) -> str:
    """One name for an ordered set of segments; Source versions holding the same segments share it."""
    body = "\n".join(f"{segment.month}:{segment.digest}" for segment in segments)
    return hashlib.sha256(body.encode()).hexdigest()


def _higher(order: Any, than: Any) -> bool:
    """Whether native order ``order`` is a strictly later version than ``than``.

    Only orders of one type compare; a missing order compares with nothing.
    """
    return (order is not None and than is not None and type(order) is type(than)
            and order > than)


@dataclass(eq=False)
class VersionGroups:
    """The business objects of one Source version that have more than one Record."""

    source_id: str
    key: str                                  # content_key of the Source version's segments
    groups: dict[str, list[Version]]          # logical_key -> its versions, in ordinal order
    _by_month: dict[str, list[tuple[int, int]]] | None = field(default=None, init=False, repr=False)
    _superseded: dict[str, np.ndarray] = field(default_factory=dict, init=False, repr=False)

    def versions(self, logical_key: str) -> list[Version] | None:
        """Every version of one business object, visible or not; None for a lone Record."""
        return self.groups.get(logical_key)

    def superseded(self, month: str, count: int) -> np.ndarray:
        """``superseded`` per local ordinal of one segment holding ``count`` Records."""
        if month not in self._superseded:
            if self._by_month is None:
                self._by_month = {}
                for versions in self.groups.values():
                    for version_month, ordinal, _, superseded in versions:
                        if superseded != NEVER:
                            self._by_month.setdefault(version_month, []).append((ordinal, superseded))
            values = np.full(count, NEVER, np.int64)
            for ordinal, superseded in self._by_month.get(month, ()):
                values[ordinal] = superseded
            self._superseded[month] = values
        return self._superseded[month]


def build(source_id: str, segments: Sequence[Segment],
          rows_of: Callable[[Segment], list[tuple[str, Any, datetime]]]) -> VersionGroups:
    """Group the Records of a Source version's segments by business object.

    ``rows_of(segment)`` gives ``(logical_key, native_order, available_at)`` per local
    ordinal. Versions are compared pairwise: a version without a native order, or with one
    of another type, neither supersedes nor is superseded, and the rest keep their order.
    So a Record's ``superseded`` depends only on versions later than it, at their own
    visible times, and a Record added after the As-of time cannot change which versions are
    latest at that time. Two passes keep memory to the keys that repeat.
    """
    counts = Counter(logical_key for segment in segments for logical_key, _, _ in rows_of(segment))
    found: dict[str, list[tuple[str, int, int, Any]]] = {key: [] for key, n in counts.items() if n > 1}
    del counts
    for segment in segments:
        for ordinal, (logical_key, native_order, available_at) in enumerate(rows_of(segment)):
            if logical_key in found:
                found[logical_key].append((segment.month, ordinal, micros(available_at), native_order))
    groups = {}
    for logical_key, members in found.items():
        groups[logical_key] = [
            (month, ordinal, available,
             min((when for _, _, when, other in members if _higher(other, order)), default=NEVER))
            for month, ordinal, available, order in members]
    return VersionGroups(source_id, content_key(segments), groups)


# --- Persistence: indexes/<INDEX_VERSION>/<source>/groups/<content key>.json ----------------

def groups_path(root: Path, source_id: str, key: str) -> Path:
    return Path(root) / "indexes" / INDEX_VERSION / source_id / "groups" / f"{key}.json"


def save(groups: VersionGroups, root: Path, segments: Sequence[Segment]) -> None:
    """Write beside the final path and rename into place, so the path holds a complete file."""
    path = groups_path(root, groups.source_id, groups.key)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"index_version": INDEX_VERSION, "source_id": groups.source_id, "key": groups.key,
            "segments": [f"{segment.month}:{segment.digest}" for segment in segments],
            "groups": groups.groups}
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temporary.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def load(root: Path, source_id: str, key: str) -> VersionGroups | None:
    """The stored groups of one set of segments, or None when they were never built."""
    path = groups_path(root, source_id, key)
    if not path.exists():
        return None
    body = json.loads(path.read_text(encoding="utf-8"))
    if (body.get("index_version"), body.get("source_id"), body.get("key")) != (INDEX_VERSION, source_id, key):
        return None
    groups = {logical_key: [tuple(version) for version in versions]
              for logical_key, versions in body["groups"].items()}
    return VersionGroups(source_id, key, groups)
