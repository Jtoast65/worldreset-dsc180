"""The base index of an Environment: built at publication, loaded per As-of time.

It has two parts, each keyed by content so Source versions share them:

- one lexical index per month segment (``lexical_index.py``), keyed by the segment's
  identity (Source, month, content digest): publishing a new month builds one index and
  reuses every other;
- one version-groups file per set of segments (``version_groups.py``): which Records are
  versions of one business object, and when each is superseded.

Layout under the store root::

    indexes/<INDEX_VERSION>/<source>/segments/<YYYY-MM>/<digest>/   one segment's index
    indexes/<INDEX_VERSION>/<source>/groups/<content key>.json       one Source version's groups

A search at an As-of time loads only the segments that hold a visible Record: every earlier
month entirely and a prefix of the As-of month (``VisiblePrefix``). Later segments are never
loaded; their Records reach a search only as version-group entries, which are filtered by
their own visible time.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from functools import cached_property
from typing import Any

import numpy as np

from worldreset.research import lexical_index as lx
from worldreset.research import version_groups as vg
from worldreset.storage.record_store import RecordStore, Segment, SourceVersionRef


def persist_environment(store: RecordStore, manifest: Any) -> dict[str, dict[str, Any]]:
    """Build and save every missing base index of an Environment's Source versions.

    Built by ``worldreset.publication.publish`` before the head moves (as ``prepare``),
    so the API only loads indexes. A segment index or groups file that is already stored with today's fingerprint is reused, so a new
    Source version that keeps every segment builds nothing. Reports what was built per segment.
    """
    report = {}
    for source_id, ref in sorted(manifest.sources.items()):
        segments = store.source_version(ref).segments
        entries = []
        for segment in segments:
            entry: dict[str, Any] = {"month": segment.month, "digest": segment.digest}
            if lx.is_current(store.root, segment.identity):
                entry["status"] = "reused"
            else:
                index = lx.build(segment.identity, store.segment_records(segment))
                lx.save(index, store.root)
                entry |= {"status": "built", "documents": len(index.record_ids), "terms": len(index.vocab),
                          "postings": len(index.postings)}
            entries.append(entry)
        key = vg.content_key(segments)
        groups = {"key": key, "status": "reused"}
        if vg.load(store.root, source_id, key) is None:
            built = vg.build(source_id, segments, store.segment_versions)
            vg.save(built, store.root, segments)
            groups = {"key": key, "status": "built", "business_objects": len(built.groups)}
        report[source_id] = {
            "version_id": ref.version_id,
            "built": sum(entry["status"] == "built" for entry in entries),
            "reused": sum(entry["status"] == "reused" for entry in entries),
            "segments": entries, "groups": groups}
    return report


@dataclass(frozen=True, eq=False)
class Part:
    """One segment of a visible prefix: its first ``n_visible`` Records (all of an earlier month)."""

    segment: Segment
    index: lx.SegmentIndex
    n_visible: int


@dataclass(eq=False)
class VisiblePrefix:
    """One Source version as it stands at one As-of time: the segments holding a visible
    Record, in month order, and the version groups that relate Records across them."""

    source_id: str
    as_of_us: int
    parts: tuple[Part, ...]
    groups: vg.VersionGroups

    @property
    def count(self) -> int:
        return sum(part.n_visible for part in self.parts)

    def first(self) -> int:
        """``available_at`` (µs) of the first visible Record; only when ``count`` is positive."""
        return int(self.parts[0].index.available[0])

    def last(self) -> int:
        part = self.parts[-1]
        return int(part.index.available[part.n_visible - 1])

    def digest(self) -> str:
        """One running hash over every visible Record's view digest, in ordinal order."""
        value = ""
        for part in self.parts:
            value = part.index.running_digest(value, part.n_visible)
        return value

    def superseded(self, part: Part) -> np.ndarray:
        """Per local ordinal of ``part``: when a higher version became visible (NEVER if none)."""
        return self.groups.superseded(part.segment.month, len(part.index.record_ids))

    def versions(self, part: Part, ordinal: int) -> list[tuple[Part, int]]:
        """The visible versions of one visible Record's business object, itself included, in
        ordinal order. Versions after the As-of time are listed in the groups but never here."""
        versions = self.groups.versions(part.index.logical_keys[ordinal])
        if versions is None:
            return [(part, ordinal)]
        return [(self._by_month[month], local) for month, local, available, _ in versions
                if available <= self.as_of_us]

    @cached_property
    def _by_month(self) -> dict[str, Part]:
        return {part.segment.month: part for part in self.parts}


class BaseIndexes:
    """The base indexes one service reads, each loaded once: from what publication stored or,
    when it stored nothing (tests, a store published without indexes), built in memory."""

    def __init__(self, store: RecordStore) -> None:
        self.store = store
        self._segments: dict[lx.Identity, lx.SegmentIndex] = {}
        self._groups: dict[tuple[str, str], vg.VersionGroups] = {}
        self._lock = threading.Lock()

    def segment(self, segment: Segment) -> lx.SegmentIndex:
        with self._lock:
            if segment.identity not in self._segments:
                self._segments[segment.identity] = (
                    lx.load(self.store.root, segment.identity)
                    or lx.build(segment.identity, self.store.segment_records(segment)))
            return self._segments[segment.identity]

    def groups(self, ref: SourceVersionRef) -> vg.VersionGroups:
        segments = self.store.source_version(ref).segments
        cache_key = (ref.source_id, vg.content_key(segments))
        with self._lock:
            if cache_key not in self._groups:
                self._groups[cache_key] = (
                    vg.load(self.store.root, *cache_key)
                    or vg.build(ref.source_id, segments, self.store.segment_versions))
            return self._groups[cache_key]

    def visible(self, ref: SourceVersionRef, as_of_us: int) -> VisiblePrefix:
        """The segments of one Source version an As-of time can see, and its version groups."""
        parts = []
        for segment in self.store.source_version(ref).segments:
            if lx.micros(segment.first_available_at) > as_of_us:
                break                                    # segments are in month order
            index = self.segment(segment)
            parts.append(Part(segment, index, index.visible_count(as_of_us)))
        return VisiblePrefix(ref.source_id, as_of_us, tuple(parts), self.groups(ref))
