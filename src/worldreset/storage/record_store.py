"""Immutable Source versions made of month segments, behind one atomic published Environment head.

A Source version is an ordered set of month segments: each segment holds the Records whose
``available_at`` falls in one UTC calendar month, as one immutable Lance dataset stored at a
path named by its content digest. The Source version's own Manifest lists its
segments and the months between the first and the last that have no Records. Staging a run
against a base Source version keeps every month the run does not touch by reference and writes
only the months it adds or changes. Identical content always maps to the same dataset, so an
unchanged month is never rewritten and older Environment versions keep reading their own files.

Reads merge the segments that hold Records visible at the As-of time and return exactly what
one whole table of the Source version would (``tests/storage/test_whole_table_equivalence.py``).

Layout under the store root::

    published-head.json                                   the Published head
    publish.lock                                          held while a publication moves the head
    environments/<environment version>.json               Environment Manifests
    sources/<source>/versions/<version id>.json            Source-version Manifests
    sources/<source>/segments/<YYYY-MM>/<digest>.lance     month segments
    runs/<source>/<version id>.json                        Adapter-run Manifests (``staged_run``)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from uuid import uuid4

import lance
import pyarrow as pa
import pyarrow.compute as pc

from worldreset.core.models import (
    AdapterRun,
    AdapterRunManifest,
    AvailabilityEvidence,
    Record,
    model_record_view,
    require_utc,
)

SEGMENT_LAYOUT = "month-segments-v1"     # the segment layout and its digest rule
RUN_LAYOUT = "adapter-run-manifest-v2"   # a typed Adapter-run Manifest plus what staging did
_REBUILD = "same record_id changed; rebuild without a base Source version"
_HEAD = "published-head.json"
_LOCK = "publish.lock"


class HeadCheck(Enum):
    """The default ``expected_head`` of ``RecordStore.publish``: no check, the head moves wherever
    it is. Only for a caller that owns the store alone (tests, a fresh build);
    ``worldreset.publication`` always passes the head it read."""

    SKIP = "skip"
_MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
_DIGEST = re.compile(r"[0-9a-f]{64}")

_ROW_SCHEMA = pa.schema([
    ("record_id", pa.string()),
    ("source_id", pa.string()),
    ("archetype", pa.string()),
    ("logical_key", pa.string()),
    ("vintage_key", pa.string()),
    ("native_order_type", pa.string()),
    ("native_order_value", pa.string()),
    ("available_at", pa.timestamp("us", tz="UTC")),
    ("availability_json", pa.string()),
    ("payload_kind", pa.string()),
    ("payload_json", pa.string()),
    ("provenance_json", pa.string()),
    ("license_tag", pa.string()),
    ("observed_at", pa.timestamp("us", tz="UTC")),
    ("semantic_digest", pa.string()),
])


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=_json_default)


def _json_default(value: object) -> str:
    if isinstance(value, datetime):
        return require_utc(value, "serialized instant").isoformat()
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def _row(record: Record) -> dict[str, object]:
    native_type = "none" if record.native_order is None else type(record.native_order).__name__
    if native_type not in ("none", "int", "str"):
        raise ValueError("native_order must be int, str, or None")
    row = {
        "record_id": record.record_id,
        "source_id": record.source_id,
        "archetype": record.archetype,
        "logical_key": record.logical_key,
        "vintage_key": record.vintage_key,
        "native_order_type": native_type,
        "native_order_value": None if record.native_order is None else str(record.native_order),
        "available_at": record.available_at,
        "availability_json": _json(asdict(record.availability)),
        "payload_kind": record.payload_kind,
        "payload_json": _json(record.payload),
        "provenance_json": _json(record.provenance),
        "license_tag": record.license_tag,
        "observed_at": record.observed_at,
    }
    # This digest lets a page identify its entire visible set without reading every body.
    row["semantic_digest"] = hashlib.sha256(_json(model_record_view(record)).encode()).hexdigest()
    return row


def _native_order(row: dict[str, object]) -> int | str | None:
    native_type, native_value = row["native_order_type"], row["native_order_value"]
    return None if native_type == "none" else int(native_value) if native_type == "int" else str(native_value)


def _record(row: dict[str, object]) -> Record:
    return Record(
        record_id=str(row["record_id"]),
        source_id=str(row["source_id"]),
        archetype=str(row["archetype"]),
        logical_key=str(row["logical_key"]),
        vintage_key=str(row["vintage_key"]),
        native_order=_native_order(row),
        available_at=row["available_at"],
        availability=AvailabilityEvidence(**json.loads(str(row["availability_json"]))),
        payload_kind=str(row["payload_kind"]),
        payload=json.loads(str(row["payload_json"])),
        provenance=json.loads(str(row["provenance_json"])),
        license_tag=str(row["license_tag"]),
        observed_at=row["observed_at"],
    )


def _safe_component(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
        raise ValueError(f"invalid storage identifier: {value!r}")
    return value


def _visible_filter(as_of: datetime) -> str:
    stamp = require_utc(as_of, "as_of").strftime("%Y-%m-%d %H:%M:%S.%f")
    return f"available_at <= timestamp '{stamp}'"


def _quoted(identifier: str) -> str:
    return "'" + identifier.replace("'", "''") + "'"


def month_of(instant: datetime) -> str:
    """The month segment an instant falls in: its UTC calendar month, as ``YYYY-MM``."""
    value = require_utc(instant, "instant")
    return f"{value.year:04d}-{value.month:02d}"


def _months(first: str, last: str) -> list[str]:
    """Every month from ``first`` to ``last``, both included."""
    year, month = (int(part) for part in first.split("-"))
    months = []
    while (current := f"{year:04d}-{month:02d}") <= last:
        months.append(current)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def _segment_digest(rows: list[dict[str, object]]) -> str:
    """SHA-256 over every stored column of every row, in local ordinal order."""
    digest = hashlib.sha256(SEGMENT_LAYOUT.encode())
    for row in rows:
        digest.update(b"\n" + _json(row).encode())
    return digest.hexdigest()


def _segment_path(source_id: str, month: str, digest: str) -> Path:
    return Path("sources") / source_id / "segments" / month / f"{digest}.lance"


@dataclass(frozen=True)
class SourceVersionRef:
    """What an Environment Manifest stores for one Source: the Source version it reads."""

    source_id: str
    version_id: str
    manifest_path: str      # the Source-version Manifest, relative to the store root
    adapter_run_id: str


@dataclass(frozen=True)
class Segment:
    """One month of a Source version: the Records whose ``available_at`` falls in ``month``
    (UTC), as one immutable Lance dataset.

    Row ``i`` of the dataset is local ordinal ``i``: rows are sorted by
    ``(available_at, record_id)``. Source versions whose month has the same content share
    the dataset, so ``identity`` is the key for anything derived from one segment.
    """

    source_id: str
    month: str                      # "YYYY-MM"
    digest: str                     # SHA-256 of the rows (see _segment_digest)
    dataset_path: str               # relative to the store root
    lance_version: int
    record_count: int
    first_available_at: datetime
    last_available_at: datetime

    @property
    def identity(self) -> tuple[str, str, str]:
        return (self.source_id, self.month, self.digest)


@dataclass(frozen=True)
class SourceVersion:
    """One Source version as its Source-version Manifest describes it."""

    source_id: str
    version_id: str
    segments: tuple[Segment, ...]        # ascending by month
    absent_months: tuple[str, ...]       # months between the first and last with no Records


@dataclass(frozen=True)
class StagedRun:
    """The Adapter-run Manifest of the run that staged one Source version, and what staging did."""

    manifest: AdapterRunManifest
    record_ids: tuple[str, ...]           # the run's Records, in the run's order
    base_source_version: str | None       # the version the run was merged onto, if any
    source_version: str                   # the Source version the run produced
    segments_written: tuple[str, ...]     # months whose dataset this run created


@dataclass(frozen=True)
class EnvironmentManifest:
    environment_version: str
    sources: dict[str, SourceVersionRef]
    created_at: datetime


@dataclass(frozen=True)
class BrowsePage:
    records: tuple[Record, ...]
    total: int
    environment_version: str
    next_offset: int | None
    visible_view_id: str


class PublishedHeadMoved(RuntimeError):
    """The Published head is no longer the one a publication was computed from.

    Publishing anyway would replace the other publication's Environment with a mapping that
    lacks what it added, so nothing is written; read the head again and publish onto it.
    """

    def __init__(self, expected: str | None, current: str | None) -> None:
        self.expected, self.current = expected, current
        super().__init__(f"the Published head moved: it is {current or 'unset'}, not "
                         f"{expected or 'unset'} as read when this publication was computed; "
                         "nothing was published, so publish again from the current head")


class RecordStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._versions: dict[tuple[str, str], SourceVersion] = {}   # parsed immutable Manifests

    # --- staging and publication -----------------------------------------------------------

    def stage(
        self, run: AdapterRun, *, base_source_version: SourceVersionRef | None = None
    ) -> SourceVersionRef:
        """Stage an immutable Source version: the base's Records plus the run's.

        A month the run does not touch keeps the base's segment by reference. A month it adds
        or changes gets a segment with the base's Records of that month plus the run's. A
        Record id already in the base must come with identical content; a changed Record
        needs a rebuild without a base. Nothing is written until every check passes.
        """
        source_id = _safe_component(run.source_id)
        _safe_component(run.run_id)
        if base_source_version is not None and base_source_version.source_id != source_id:
            raise ValueError("base Source version belongs to another Source")
        incoming: dict[str, Record] = {}
        for record in run.records:
            old = incoming.get(record.record_id)
            if old is not None and old != record:
                raise ValueError(_REBUILD)
            incoming[record.record_id] = record
        by_month: dict[str, dict[str, Record]] = {}
        for record in incoming.values():
            by_month.setdefault(month_of(record.available_at), {})[record.record_id] = record

        # Plan every month before writing: a kept base segment, or the Records of a new one.
        plan: dict[str, Segment | list[Record]] = {}
        base = () if base_source_version is None else self.source_version(base_source_version).segments
        incoming_ids = pa.array(list(incoming), pa.string())
        for segment in base:
            if segment.month in by_month:
                existing = {record.record_id: record for record in self.segment_records(segment)}
                if any(existing[rid] != incoming[rid] for rid in existing.keys() & incoming.keys()):
                    # A parser/time-rule correction rebuilds a new complete version explicitly.
                    raise ValueError(_REBUILD)
                plan[segment.month] = list((existing | by_month[segment.month]).values())
            else:
                # Ids only. A run Record found in a month it does not touch has moved months.
                ids = self._open(segment).to_table(columns=["record_id"]).column("record_id")
                if len(incoming_ids) and pc.any(pc.is_in(ids, value_set=incoming_ids)).as_py():
                    raise ValueError(_REBUILD)
                plan[segment.month] = segment
        for month, records in by_month.items():
            plan.setdefault(month, list(records.values()))

        segments, written = [], []
        for month in sorted(plan):
            planned = plan[month]
            if isinstance(planned, Segment):
                segments.append(planned)
                continue
            segment, created = self._write_segment(source_id, month, planned)
            segments.append(segment)
            if created:
                written.append(month)

        version_id = uuid4().hex
        manifest_path = Path("sources") / source_id / "versions" / f"{version_id}.json"
        months = [segment.month for segment in segments]
        self._write_immutable(self.root / manifest_path, {
            "layout": SEGMENT_LAYOUT,
            "source_id": source_id,
            "version_id": version_id,
            "adapter_run_id": run.run_id,
            "base_source_version": None if base_source_version is None else base_source_version.version_id,
            "record_count": sum(segment.record_count for segment in segments),
            "segments": [{key: value for key, value in asdict(segment).items() if key != "source_id"}
                         for segment in segments],
            # Months with no Records. Whether that is a gap in acquisition is the Adapter run's Gaps.
            "absent_months": [month for month in _months(months[0], months[-1]) if month not in months]
                             if months else [],
        })
        ref = SourceVersionRef(source_id, version_id, str(manifest_path), run.run_id)

        run_payload = {
            "layout": RUN_LAYOUT,
            "manifest": run.manifest.as_json(),
            "record_ids": [record.record_id for record in run.records],
            "base_source_version": None if base_source_version is None else base_source_version.version_id,
            "result_source_version": version_id,
            "segments_written": written,      # months whose dataset this run created
        }
        run_path = self.root / "runs" / source_id / f"{version_id}.json"
        self._write_immutable(run_path, run_payload)
        return ref

    def staged_run(self, ref: SourceVersionRef) -> StagedRun:
        """Read back the Adapter-run Manifest persisted when ``ref`` was staged."""
        source_id, version_id = _safe_component(ref.source_id), _safe_component(ref.version_id)
        payload = self._read_json(self.root / "runs" / source_id / f"{version_id}.json")
        if payload.get("layout") != RUN_LAYOUT:
            raise ValueError(f"the Adapter-run Manifest of Source version {version_id} predates the "
                             "typed layout; its JSON is kept as written")
        staged = StagedRun(
            manifest=AdapterRunManifest.from_json(payload["manifest"]),
            record_ids=tuple(payload["record_ids"]),
            base_source_version=payload["base_source_version"],
            source_version=payload["result_source_version"],
            segments_written=tuple(payload["segments_written"]),
        )
        if (staged.source_version, staged.manifest.run_id) != (version_id, ref.adapter_run_id):
            raise ValueError("Adapter-run Manifest does not match its Source version")
        return staged

    def publish(self, sources: Mapping[str, SourceVersionRef],
                prepare: Callable[[EnvironmentManifest], object] | None = None, *,
                expected_head: str | None | HeadCheck = HeadCheck.SKIP) -> EnvironmentManifest:
        """Publish one full Source mapping; callers carry forward unchanged Sources.

        Use ``worldreset.publication.publish``, which carries them forward and passes the
        arguments below; call this directly only on a store nothing else publishes to.

        ``prepare`` builds the derived indexes of the would-be Environment. It runs before
        anything is written, so a failure leaves the previous Published head (or none) in place.

        ``expected_head`` is the head the mapping was computed from: the Environment version
        ``head()`` returned, or None for a store with no head yet. If the head is another one,
        this raises ``PublishedHeadMoved`` and writes nothing, so two publications computed
        from the same head cannot both land and the second cannot drop what the first added.
        The head is checked before ``prepare`` (a long index build is not wasted on a stale
        mapping) and again under an exclusive lock on ``publish.lock``, inside which the
        Environment Manifest is written and the head moved; the lock covers one host only.
        Without ``expected_head`` the head moves wherever it is.
        """
        if not sources:
            raise ValueError("cannot publish an empty Environment")
        for key, ref in sources.items():
            if key != ref.source_id:
                raise ValueError("Source mapping key does not match Source version")
            for segment in self.source_version(ref).segments:
                self._open(segment)        # every dataset must open before the head can move
        self._require_head(expected_head)
        version = uuid4().hex
        manifest = EnvironmentManifest(version, dict(sources), datetime.now(UTC))
        if prepare is not None:
            prepare(manifest)
        payload = {
            "environment_version": version,
            "created_at": manifest.created_at.isoformat(),
            "sources": {key: asdict(ref) for key, ref in sorted(sources.items())},
        }
        with self._publish_lock():
            # Another publication may have moved the head while the indexes were built.
            self._require_head(expected_head)
            self._write_immutable(self.root / "environments" / f"{version}.json", payload)
            # The final replace is the only point at which readers can see the new view.
            self._write_atomic(self.root / _HEAD, {"environment_version": version})
        return manifest

    def head(self) -> str | None:
        """The Environment version the Published head selects, or None when nothing has been
        published. A head that exists but cannot be read raises; it never reads as no head."""
        try:
            payload = self._read_json(self.root / _HEAD)
        except FileNotFoundError:
            return None
        return _safe_component(str(payload["environment_version"]))

    def resolve(self, environment_version: str | None = None) -> EnvironmentManifest:
        """Read a named immutable Manifest or atomically selected Published head."""
        if environment_version is None:
            environment_version = self.head()
            if environment_version is None:
                raise FileNotFoundError(f"no Published head in {self.root}")
        version = _safe_component(environment_version)
        payload = self._read_json(self.root / "environments" / f"{version}.json")
        sources = {}
        for key, ref in payload["sources"].items():
            if "manifest_path" not in ref:
                raise ValueError(f"Environment version {version} uses the whole-table layout from "
                                 "before month segments; republish its Sources")
            sources[key] = SourceVersionRef(**ref)
        return EnvironmentManifest(
            environment_version=version,
            sources=sources,
            created_at=datetime.fromisoformat(payload["created_at"]),
        )

    # --- segments (for derived indexes) ----------------------------------------------------

    def source_version(self, ref: SourceVersionRef) -> SourceVersion:
        """The segments and absent months of one Source version, from its Manifest."""
        key = (_safe_component(ref.source_id), _safe_component(ref.version_id))
        expected = Path("sources") / ref.source_id / "versions" / f"{ref.version_id}.json"
        if Path(ref.manifest_path) != expected:
            raise ValueError("unexpected Source-version Manifest path")
        if key not in self._versions:
            payload = self._read_json(self.root / expected)
            if payload.get("layout") != SEGMENT_LAYOUT:
                raise ValueError(f"unknown Source-version layout {payload.get('layout')!r}")
            if (payload["source_id"], payload["version_id"]) != key:
                raise ValueError("Source-version Manifest does not match its reference")
            segments = tuple(_segment(ref.source_id, item) for item in payload["segments"])
            self._versions[key] = SourceVersion(ref.source_id, ref.version_id, segments,
                                                tuple(payload["absent_months"]))
        return self._versions[key]

    def segment_records(self, segment: Segment) -> list[Record]:
        """Every Record of one segment, visible or not, in local ordinal order.

        Like ``source_version_records``: only for building derived indexes.
        """
        return [_record(row) for row in self._open(segment).to_table().to_pylist()]

    def segment_versions(self, segment: Segment) -> list[tuple[str, int | str | None, datetime]]:
        """``(logical_key, native_order, available_at)`` of every row of one segment, visible
        or not, in local ordinal order.

        What relates the versions of one business object across segments (which Record a
        later version supersedes); it reads four small columns and never a payload. Only for
        building derived indexes.
        """
        table = self._open(segment).to_table(
            columns=["logical_key", "native_order_type", "native_order_value", "available_at"])
        return [(row["logical_key"], _native_order(row), row["available_at"]) for row in table.to_pylist()]

    # --- time-gated reads ------------------------------------------------------------------

    def browse(
        self,
        *,
        source_id: str,
        as_of: datetime,
        limit: int = 50,
        offset: int = 0,
        environment_version: str | None = None,
    ) -> BrowsePage:
        if limit < 1 or offset < 0:
            raise ValueError("limit must be positive and offset nonnegative")
        manifest = self.resolve(environment_version)
        ref = manifest.sources.get(source_id)
        if ref is None:
            eligible_metadata = []
            page = []
        else:
            eligible_metadata = [
                {**row, "segment": segment}
                for segment in self._visible_segments(ref, as_of)
                for row in self._scan(segment, as_of, columns=["record_id", "available_at", "semantic_digest"])
            ]
            eligible_metadata.sort(key=lambda item: (item["available_at"], item["record_id"]))
            page = self._fetch(eligible_metadata[offset:offset + limit], as_of)
        next_offset = offset + limit if offset + limit < len(eligible_metadata) else None
        # Future-only Records cannot change the sorted eligible digest sequence.
        view_id = hashlib.sha256(_json({
            "source_id": source_id,
            "as_of": require_utc(as_of, "as_of"),
            "digests": [item["semantic_digest"] for item in eligible_metadata],
        }).encode()).hexdigest()
        return BrowsePage(tuple(page), len(eligible_metadata), manifest.environment_version,
                          next_offset, view_id)

    def get(
        self, *, record_id: str, as_of: datetime, environment_version: str | None = None
    ) -> Record | None:
        """Hidden and nonexistent Record IDs both return None."""
        manifest = self.resolve(environment_version)
        for ref in manifest.sources.values():
            for segment in self._visible_segments(ref, as_of):
                # The identifier predicate narrows Lance IO without changing the time gate.
                rows = self._scan(segment, as_of, also=f"record_id = {_quoted(record_id)}", limit=1)
                if rows:
                    return _record(rows[0])
        return None

    def visible_records(
        self, *, source_id: str, as_of: datetime, environment_version: str
    ) -> list[Record]:
        """Enumerate a pinned eligible corpus before projection or ranking statistics."""
        ref = self.resolve(environment_version).sources.get(source_id)
        return [] if ref is None else self._visible(ref, as_of)

    def latest_visible(
        self,
        *,
        source_id: str,
        logical_key: str,
        as_of: datetime,
        environment_version: str | None = None,
    ) -> Record | None:
        """Choose native revision order only after the visibility filter."""
        manifest = self.resolve(environment_version)
        ref = manifest.sources.get(source_id)
        if ref is None:
            return None
        eligible = [record for record in self._visible(ref, as_of) if record.logical_key == logical_key]
        if not eligible:
            return None
        order_types = {type(record.native_order) for record in eligible}
        if None in (record.native_order for record in eligible) or len(order_types) != 1:
            raise ValueError("latest_visible requires one comparable native revision order")
        maximum = max(record.native_order for record in eligible)
        tied = [record for record in eligible if record.native_order == maximum]
        if len({record.vintage_key for record in tied}) > 1:
            raise ValueError("latest_visible has ambiguous native revision order")
        return min(tied, key=lambda record: record.record_id)

    def source_version_records(self, ref: SourceVersionRef) -> list[Record]:
        """Every Record of one immutable Source version, visible or not, by ``record_id``.

        Only for building derived indexes, which restrict each query to the visible
        prefix themselves. Never return this list, or anything counted from it, to a caller.
        """
        records = [record for segment in self.source_version(ref).segments
                   for record in self.segment_records(segment)]
        return sorted(records, key=lambda record: record.record_id)

    def visible_by_ids(
        self, *, ref: SourceVersionRef, as_of: datetime, record_ids: list[str]
    ) -> list[Record]:
        """Fetch a page of Records by ID, in the given order, through the time gate.

        Every id must be visible at ``as_of``. Segments are searched in month order until
        every id is found.
        """
        found: dict[str, Record] = {}
        for segment in self._visible_segments(ref, as_of):
            missing = [identifier for identifier in dict.fromkeys(record_ids) if identifier not in found]
            if not missing:
                break
            found |= self._by_ids(segment, as_of, missing)
        return [found[identifier] for identifier in record_ids]

    def segment_records_at(self, segment: Segment, ordinals: list[int], *, as_of: datetime) -> list[Record]:
        """The Records at these local ordinals of one segment, in the given order.

        For a caller that knows where a Record lives, such as a per-segment index: one
        positional read instead of a scan. Every Record must be visible at ``as_of``; asking
        for a later one is a caller bug and raises rather than revealing it.
        """
        as_of = require_utc(as_of, "as_of")
        records = [_record(row) for row in self._open(segment).take(list(ordinals)).to_pylist()]
        if any(record.available_at > as_of for record in records):
            raise ValueError("segment_records_at asked for a Record that is not visible at as_of")
        return records

    # --- internals -------------------------------------------------------------------------

    def _require_head(self, expected: str | None | HeadCheck) -> None:
        if expected is HeadCheck.SKIP:
            return
        current = self.head()
        if current != expected:
            raise PublishedHeadMoved(expected, current)

    @contextmanager
    def _publish_lock(self) -> Iterator[None]:
        """Exclusive across processes and threads on this host. ``flock`` binds the lock to
        this open file, and the system drops it when the file closes, even if the process dies,
        so a crashed publication never leaves the store locked."""
        import fcntl  # POSIX only; imported here so reading a store needs no fcntl

        self.root.mkdir(parents=True, exist_ok=True)
        # flock needs no write access: read-only, and readable and writable by everyone the umask
        # allows, so another user publishing into a group-writable shared store can open it.
        descriptor = os.open(self.root / _LOCK, os.O_RDONLY | os.O_CREAT, 0o666)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)

    def _write_segment(self, source_id: str, month: str, records: list[Record]) -> tuple[Segment, bool]:
        """The segment holding exactly ``records``, and whether this call wrote its dataset.

        The path is named by the content digest, so a month whose content already exists
        (unchanged by a run, or rebuilt identically) reuses that dataset untouched.
        """
        ordered = sorted(records, key=lambda record: (record.available_at, record.record_id))
        rows = [_row(record) for record in ordered]
        digest = _segment_digest(rows)
        relative = _segment_path(source_id, month, digest)
        path = self.root / relative
        created = False
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            # Written beside its final path, then renamed: a segment path only holds a complete dataset.
            temporary = path.with_name(f".{digest}.{uuid4().hex}.tmp")
            lance.write_dataset(pa.Table.from_pylist(rows, schema=_ROW_SCHEMA), str(temporary))
            try:
                os.rename(temporary, path)
                created = True
            except OSError:
                if not path.exists():
                    raise
                shutil.rmtree(temporary)        # a concurrent run wrote the same content first
            self._sync_directory(path.parent)
        segment = Segment(source_id, month, digest, str(relative), lance.dataset(str(path)).version,
                          len(rows), ordered[0].available_at, ordered[-1].available_at)
        return segment, created

    def _open(self, segment: Segment):
        return lance.dataset(str(self.root / segment.dataset_path), version=segment.lance_version)

    def _visible_segments(self, ref: SourceVersionRef, as_of: datetime) -> list[Segment]:
        """Segments with at least one Record visible at ``as_of``; later ones are never opened."""
        as_of = require_utc(as_of, "as_of")
        return [segment for segment in self.source_version(ref).segments
                if segment.first_available_at <= as_of]

    def _scan(self, segment: Segment, as_of: datetime, *, also: str | None = None,
              columns: list[str] | None = None, limit: int | None = None) -> list[dict[str, object]]:
        """Rows of one segment visible at ``as_of`` (and matching ``also``), in row order."""
        predicate = _visible_filter(as_of) + (f" AND {also}" if also else "")
        return self._open(segment).scanner(
            filter=predicate, columns=columns, limit=limit, prefilter=True, fast_search=False,
        ).to_table().to_pylist()

    def _by_ids(self, segment: Segment, as_of: datetime, ids: list[str]) -> dict[str, Record]:
        rows = self._scan(segment, as_of, also="record_id IN (" + ",".join(map(_quoted, ids)) + ")")
        return {str(row["record_id"]): _record(row) for row in rows}

    def _fetch(self, items: list[dict[str, object]], as_of: datetime) -> list[Record]:
        """Records of browse items, each read from the segment its metadata came from."""
        wanted: dict[Segment, list[str]] = {}
        for item in items:
            wanted.setdefault(item["segment"], []).append(str(item["record_id"]))
        found: dict[str, Record] = {}
        for segment, ids in wanted.items():
            found |= self._by_ids(segment, as_of, ids)
        return [found[str(item["record_id"])] for item in items]

    def _visible(self, ref: SourceVersionRef, as_of: datetime) -> list[Record]:
        records = [_record(row) for segment in self._visible_segments(ref, as_of)
                   for row in self._scan(segment, as_of)]
        # The order one whole table gave: rows sorted by record_id.
        return sorted(records, key=lambda record: record.record_id)

    def _write_immutable(self, path: Path, value: object) -> None:
        if path.exists():
            raise FileExistsError(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(_json(value) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        self._sync_directory(path.parent)

    def _write_atomic(self, path: Path, value: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        with temporary.open("x", encoding="utf-8") as stream:
            stream.write(_json(value) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        self._sync_directory(path.parent)

    @staticmethod
    def _sync_directory(path: Path) -> None:
        directory = os.open(path, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    @staticmethod
    def _read_json(path: Path) -> dict:
        with path.open(encoding="utf-8") as stream:
            return json.load(stream)


def _segment(source_id: str, item: dict[str, object]) -> Segment:
    """One segment entry of a Source-version Manifest, with its path checked."""
    month, digest = str(item["month"]), str(item["digest"])
    if not _MONTH.fullmatch(month) or not _DIGEST.fullmatch(digest):
        raise ValueError(f"invalid segment entry: {month!r} {digest!r}")
    if Path(str(item["dataset_path"])) != _segment_path(source_id, month, digest):
        raise ValueError("unexpected segment dataset path")
    return Segment(
        source_id=source_id, month=month, digest=digest, dataset_path=str(item["dataset_path"]),
        lance_version=int(item["lance_version"]), record_count=int(item["record_count"]),
        first_available_at=datetime.fromisoformat(str(item["first_available_at"])),
        last_available_at=datetime.fromisoformat(str(item["last_available_at"])),
    )
