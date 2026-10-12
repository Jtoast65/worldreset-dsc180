"""Publish a change to the Published head: the one path every publish script takes.

A caller hands over the Adapter runs to publish, each with a mode:

- ``fresh``: the run alone becomes the Source's new Source version (a rebuild);
- ``merge``: the run is staged onto the Source version the head publishes, keeping by
  reference every month it does not touch.

Behind :func:`publish`, in this order:

1. The Published head is read once. Before anything is written, a publication that cannot be
   right is refused: no runs, a run without Records, a Source twice, an unregistered Source,
   a filter value stored in another type than the Source's catalog declares (named by its
   Record id), an unreadable head, a merge with no published Source version, and an image
   Record whose Raw capture is missing or disagrees with it, or whose bytes already in the
   store differ (each read, never written, and named by its Record id).
2. Every Source the runs do not touch is carried forward from that head unchanged.
3. The runs are staged as Source versions.
4. The bytes the runs' image Records reference are copied from their Raw captures into
   ``attachments/``, so any Source with image Records gets them, whichever script publishes it.
   Each file is written beside its path and renamed into place, so the path never holds part
   of an image, even if the copy is interrupted or two publications copy it at once.
5. Every index the effective Retrievers need for the would-be Environment is built or reused
   (``prepare_environment``: the base index of each segment, then each Retriever's own).
6. Only then are the Environment Manifest and the head written, and only if the head is still
   the one read in step 1 (``RecordStore.publish`` with ``expected_head``). Otherwise
   ``PublishedHeadMoved`` is raised: another publication landed meanwhile, and publishing
   this mapping would drop what it added. Publish again; the head is read afresh.

A refusal or failure at any step leaves the head where it was, and no Environment Manifest
references what a failed publication wrote, so readers never see it. Month segments, indexes
and attachment bytes are keyed by content: a later publication of the same content reuses
them. The Source-version and Adapter-run Manifests it staged are named by a fresh id each
time and stay behind unreferenced, for a garbage collection that is not built yet.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from worldreset.adapters.capture import CapturedArtifact, load_capture
from worldreset.adapters.registry import package_name, source_ids, spec
from worldreset.core.models import TOMBSTONE, AdapterRun
from worldreset.research.retrieval import prepare_environment
from worldreset.research.retrieval.settings import RetrievalSettings
from worldreset.research.service import mistyped_filter_value
from worldreset.storage.record_store import (
    PublishedHeadMoved,
    RecordStore,
    SourceVersionRef,
)

__all__ = ["MODES", "Change", "HeadPin", "Mode", "PublicationRefused", "PublicationReport",
           "PublishedHeadMoved", "SourceReport", "publish"]

Mode = Literal["fresh", "merge"]
MODES = ("fresh", "merge")


class HeadPin(Enum):
    """The default ``expected_head`` of :func:`publish`: the head the call itself reads."""

    AS_READ = "as read"


class PublicationRefused(ValueError):
    """A publication refused before anything was written; the head did not move."""


@dataclass(frozen=True)
class Change:
    """One Source's part of a publication: an Adapter run and how it meets the published
    Source version. ``raw_root`` holds the run's Raw captures; it is needed only when the run
    has image Records, whose bytes are copied from there."""

    run: AdapterRun
    mode: Mode
    raw_root: Path | None = None


@dataclass(frozen=True)
class SourceReport:
    """What a publication did to one Source it published a run of."""

    run_id: str
    mode: Mode
    source_version: SourceVersionRef
    replaced_version_id: str | None     # the Source version the head published before, if any
    record_count_in_run: int
    record_count: int                   # Records in the new Source version
    gap_count: int                      # the run's Gaps
    # Months whose segment the replaced Source version did not have (new or changed content),
    # and months whose segment it already had (kept by reference, or rebuilt identically).
    # Not the Adapter-run Manifest's ``segments_written``, the datasets one staging created.
    segments_new: tuple[str, ...]
    segments_kept: tuple[str, ...]
    attachments_added: int              # image files copied into the store by this publication


@dataclass(frozen=True)
class PublicationReport:
    environment_version: str
    previous_environment_version: str | None
    sources: dict[str, SourceReport]      # the Sources whose runs were published
    carried_forward: tuple[str, ...]      # the Sources published unchanged from the previous head
    # What ``prepare_environment`` built or reused: per Source, its segments' base indexes and
    # groups; under "retrievers", each Retriever's own (vector segments).
    indexes: dict[str, Any]


def publish(store: RecordStore, changes: Sequence[Change], *,
            expected_head: str | None | HeadPin = HeadPin.AS_READ,
            settings: RetrievalSettings | None = None) -> PublicationReport:
    """Publish ``changes`` onto the Published head of ``store`` (see the module docstring).

    ``expected_head`` pins the head the caller already relied on, for example after checking
    what it publishes: the Environment version it read, or None for "no head yet". A head
    other than that raises ``PublishedHeadMoved`` before anything is written.

    ``settings`` are the retrieval settings the service will run with, so publication builds
    the indexes its searches will read. None reads the environment once, here,
    before anything is staged, so a malformed variable fails before any work is done.

    Raises ``PublicationRefused`` for a publication that cannot be right, ``PublishedHeadMoved``
    when the head moved, and whatever an index build raises (such as a missing Embedder); the
    head stays where it was in every case.
    """
    settings = RetrievalSettings.from_environment() if settings is None else settings
    _refuse_bad_changes(changes)
    head, published = _read_head(store)
    if expected_head is not HeadPin.AS_READ and expected_head != head:
        raise PublishedHeadMoved(expected_head, head)
    images: dict[str, list[CapturedArtifact]] = {}
    for change in changes:
        source_id = change.run.source_id
        if change.mode == "merge" and source_id not in published:
            raise PublicationRefused(f"{source_id} has no published Source version to merge onto; "
                                     "use fresh first")
        images[source_id] = _image_captures(store, change)

    staged: dict[str, SourceVersionRef] = {}
    for change in changes:
        base = published.get(change.run.source_id) if change.mode == "merge" else None
        staged[change.run.source_id] = store.stage(change.run, base_source_version=base)
    # Attachment bytes land before the head can expose the image Records that reference them.
    added = {source_id: sum(_attachment(store, capture) for capture in captures)
             for source_id, captures in images.items()}

    indexes: dict[str, Any] = {}
    environment = store.publish(
        {**published, **staged},
        # Readers only load indexes; built before the head moves, so a failed build publishes nothing.
        prepare=lambda manifest: indexes.update(prepare_environment(store, manifest, settings)),
        expected_head=head)
    return PublicationReport(
        environment_version=environment.environment_version,
        previous_environment_version=head,
        sources={change.run.source_id: _source_report(store, change, staged[change.run.source_id],
                                                      published.get(change.run.source_id),
                                                      added[change.run.source_id])
                 for change in changes},
        carried_forward=tuple(sorted(set(published) - set(staged))),
        indexes=indexes)


def _refuse_bad_changes(changes: Sequence[Change]) -> None:
    """The refusals that need only the runs themselves."""
    if not changes:
        raise PublicationRefused("no Adapter runs to publish")
    for change in changes:
        if change.mode not in MODES:
            raise PublicationRefused(f"mode must be fresh or merge, not {change.mode!r}")
    twice = sorted(source for source, count in Counter(c.run.source_id for c in changes).items() if count > 1)
    if twice:
        raise PublicationRefused(f"one run per Source and publication; {twice} appear more than once")
    unknown = sorted(c.run.source_id for c in changes if c.run.source_id not in source_ids())
    if unknown:
        raise PublicationRefused(f"{unknown} not registered; a Source is a package under "
                                 "worldreset/adapters/ (scripts/new-source.py creates one)")
    empty = sorted(c.run.source_id for c in changes if not c.run.records)
    if empty:
        # Publishing an empty Source version would hide every Record the Source had.
        raise PublicationRefused(f"No queryable Records for {empty}; nothing was published")
    for change in changes:
        # Served, such a value matches no filter on its field (the integer 101 stored as "101"),
        # and nothing else says so: the Adapter's tests and the dry run pass.
        source_id = change.run.source_id
        problem = mistyped_filter_value(spec(source_id).catalog["fields"], change.run.records)
        if problem:
            raise PublicationRefused(
                f"{source_id}: {problem}. Make the Adapter store the declared type, or declare the "
                f"type it stores in SPEC.catalog['fields'] (worldreset/adapters/{package_name(source_id)}/"
                "__init__.py); nothing was published")
        # A tombstone hides only versions it replaces; under another policy it would hide nothing.
        if spec(source_id).catalog["versions"] != "replace" and any(
                record.payload_kind == TOMBSTONE for record in change.run.records):
            raise PublicationRefused(
                f"{source_id} emits tombstones but its SPEC versions is "
                f"{spec(source_id).catalog['versions']!r}: declare \"versions\": \"replace\" "
                "(worldreset/adapters/snapshot_rows.py); nothing was published")


def _read_head(store: RecordStore) -> tuple[str | None, dict[str, SourceVersionRef]]:
    """The head's Environment version and Source mapping; empty when nothing is published."""
    try:
        head = store.head()
        return head, ({} if head is None else dict(store.resolve(head).sources))
    except (OSError, ValueError, KeyError) as error:
        # A broken existing head is an error, not permission to publish over it as if empty.
        raise PublicationRefused(f"the Published head of {store.root} cannot be read ({error}); "
                                 "repair it before publishing") from error


def _attachment_path(store: RecordStore, capture: CapturedArtifact) -> Path:
    return store.root / "attachments" / f"{capture.sha256}.png"


def _image_captures(store: RecordStore, change: Change) -> list[CapturedArtifact]:
    """The verified Raw capture of each image Record of a run, read and never written; any
    image Record whose bytes cannot be published as they are refuses the publication."""
    captures = []
    for record in change.run.records:
        if record.payload_kind != "image":
            continue
        if change.raw_root is None:
            raise PublicationRefused(f"image Record {record.record_id}: give the raw root its bytes "
                                     "are copied from")
        try:
            details = record.payload["attachment"]
            if details["media_type"] != "image/png":
                raise ValueError("the bounded attachment writer supports PNG only")
            capture = load_capture(change.raw_root, details["raw_locator"])   # checks bytes against sidecar
            if capture.sha256 != details["sha256"] or capture.size != details["bytes"]:
                raise ValueError("image Record and retained raw capture disagree")
            destination = _attachment_path(store, capture)
            if destination.exists():
                data = destination.read_bytes()
                if len(data) != capture.size or hashlib.sha256(data).hexdigest() != capture.sha256:
                    raise ValueError(f"retained attachment differs from its image Record: {destination}")
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise PublicationRefused(f"image Record {record.record_id}: {error}") from error
        captures.append(capture)
    return captures


def _attachment(store: RecordStore, capture: CapturedArtifact) -> bool:
    """Copy one verified capture into ``attachments/``; False when the bytes are already there."""
    destination = _attachment_path(store, capture)
    if destination.exists():
        return False        # checked in _image_captures; any writer renames complete bytes into place
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Written beside its final path, synced and renamed: an interrupted copy, or two publications
    # copying the same image, never leave part of it at the path readers and later checks use.
    temporary = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp")
    try:
        shutil.copyfile(capture.path, temporary)
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def _source_report(store: RecordStore, change: Change, ref: SourceVersionRef,
                   replaced: SourceVersionRef | None, attachments: int) -> SourceReport:
    segments = store.source_version(ref).segments
    before = set() if replaced is None else {s.identity for s in store.source_version(replaced).segments}
    return SourceReport(
        run_id=change.run.run_id, mode=change.mode, source_version=ref,
        replaced_version_id=None if replaced is None else replaced.version_id,
        record_count_in_run=len(change.run.records),
        record_count=sum(segment.record_count for segment in segments),
        gap_count=len(change.run.gaps),
        segments_new=tuple(s.month for s in segments if s.identity not in before),
        segments_kept=tuple(s.month for s in segments if s.identity in before),
        attachments_added=attachments)
