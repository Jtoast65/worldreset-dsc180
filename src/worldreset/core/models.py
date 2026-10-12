"""Shared chronological Record and Adapter-run values.

Adapters establish availability from Source evidence; storage only accepts the
resulting UTC instant and never guesses a historical publication time.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

Precision = Literal["exact", "day", "month"]

# The payload kind of a tombstone: a version of a business object saying the object was deleted
# from the Source (a row gone from a table that is published only as whole snapshots). It has
# the object's logical_key, a native_order above the version it deletes, the time the deletion
# became public as its available_at, and no text. Search never returns it; as the latest version
# of its object it hides the earlier ones from its own available_at on, and a later version
# brings the object back. Only Sources with "replace" versions emit it
# (worldreset/adapters/snapshot_rows.py builds them).
TOMBSTONE = "tombstone"
AvailabilityBasis = Literal[
    "direct_public_time", "source_declared_time", "exact_payload_capture"
]


def require_utc(value: datetime, name: str) -> datetime:
    """Reject naive/non-UTC instants at the shared storage boundary."""
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError(f"{name} must be timezone-aware UTC")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class AvailabilityEvidence:
    precision: Precision
    basis: AvailabilityBasis
    reference: str
    source_local_zone: str | None = None

    def __post_init__(self) -> None:
        if self.precision not in ("exact", "day", "month"):
            raise ValueError("unsupported availability precision")
        if self.basis not in (
            "direct_public_time", "source_declared_time", "exact_payload_capture"
        ):
            raise ValueError("unsupported availability basis")
        if not self.reference:
            raise ValueError("availability evidence needs a reference to exact content")
        if self.precision in ("day", "month") and not self.source_local_zone:
            raise ValueError("coarse availability evidence needs a Source-local zone")
        if self.source_local_zone:
            try:
                ZoneInfo(self.source_local_zone)
            except ZoneInfoNotFoundError as exc:
                raise ValueError("unknown Source-local zone") from exc


@dataclass(frozen=True)
class Record:
    record_id: str
    source_id: str
    archetype: str
    logical_key: str
    vintage_key: str
    native_order: int | str | None
    available_at: datetime
    availability: AvailabilityEvidence
    payload_kind: str
    payload: dict[str, Any]
    provenance: dict[str, Any]
    license_tag: str
    observed_at: datetime | None = None

    def __post_init__(self) -> None:
        for name in (
            "record_id", "source_id", "archetype", "logical_key", "vintage_key",
            "payload_kind", "license_tag",
        ):
            if not getattr(self, name):
                raise ValueError(f"{name} must be nonempty")
        object.__setattr__(self, "available_at", require_utc(self.available_at, "available_at"))
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", require_utc(self.observed_at, "observed_at"))
        if not isinstance(self.payload, dict) or not isinstance(self.provenance, dict):
            raise TypeError("payload and provenance must be dictionaries")


def model_record_view(record: Record) -> dict[str, Any]:
    """The news slice's visible Record fields, shared by storage view IDs and API output."""
    return {
        "record_id": record.record_id,
        "source_id": record.source_id,
        "available_at": record.available_at,
        "payload_kind": record.payload_kind,
        "payload": record.payload,
    }


@dataclass(frozen=True)
class Gap:
    source_id: str
    locator: str | None
    reason: str
    status: Literal["open", "filled"] = "open"
    time_range: tuple[str | None, str | None] | None = None
    vintage_range: tuple[str | None, str | None] | None = None


_SHA256 = re.compile(r"[0-9a-f]{64}")


def reason_code(reason: str) -> str:
    """A Gap reason is ``<code>`` or ``<code>:<detail>``; counts group Gaps by the code."""
    return reason.split(":", 1)[0]


@dataclass(frozen=True)
class RawCaptureEntry:
    """One Raw capture a run read and verified, as its Adapter-run Manifest lists it.

    ``locator`` is the path under the Source's raw root; ``sha256`` and ``size`` are the
    checksum of the retained bytes; ``captured_at`` is when they were captured (UTC).
    """

    locator: str
    sha256: str
    size: int
    captured_at: datetime
    url: str
    content_type: str | None = None

    def __post_init__(self) -> None:
        if not self.locator or not self.url:
            raise ValueError("a Raw capture entry needs a locator and a URL")
        if not _SHA256.fullmatch(self.sha256):
            raise ValueError("a Raw capture entry needs a lower-case hex SHA-256")
        if self.size < 0:
            raise ValueError("a Raw capture cannot have a negative size")
        object.__setattr__(self, "captured_at", require_utc(self.captured_at, "captured_at"))


@dataclass(frozen=True)
class RunCounts:
    """The standard counts of one Adapter run.

    - ``expected_records``: the Records the selection asks for, when the Adapter can tell before
      parsing (one per named edition, vintage, accession, revision or candle slot); None when it
      cannot (a news day holds an unknown number of articles). A run can emit more when a
      capture holds a later Vintage of a selected item.
    - ``emitted_records``: the Records in the run.
    - ``duplicate_copies``: identical copies of one native item that collapsed into one.
    - ``raw_only_rows``: rows of tabular or paged Raw captures (a Parquet or CSV row, an item of
      an API page, a workbook row) that were read but became no Record; each is under a Gap.
    - ``gaps_by_reason``: Gaps per reason code (the reason up to its first ":").
    """

    expected_records: int | None
    emitted_records: int
    duplicate_copies: int
    raw_only_rows: int
    gaps_by_reason: dict[str, int]


@dataclass(frozen=True)
class AdapterRunManifest:
    """The declaration of what one Adapter run produced (CONTEXT.md).

    ``first_available_at`` and ``last_available_at`` are the coverage window: the earliest and
    latest Available-at of the run's Records (None without Records).

    ``complete_coverage_frontier`` is the one claim of completeness: every Record the Source made
    available from the start of the selection's time window up to and including this instant is
    in the run, and no Gap falls before it. It is never later than the earliest capture the run
    read: nothing published after that moment can be in the run. Only a selection that is one
    contiguous time window (a range of days) can state it; it is None for a selection of named
    items (editions, vintages, accessions, revisions, a storm), when the window's first period
    has a Gap, and when the run read no capture.

    ``discovery_cursor`` is an opaque, Source-specific position where the next discovery run
    resumes (the last selected day, edition, vintage, storm or revision); None when the Source
    has no such position. It says where the selection ends, not that the run succeeded: the
    Gaps and the frontier say that. Each Source card says what it holds.

    ``extras`` holds the Source-specific facts no standard field carries; it must be plain JSON.
    """

    run_id: str
    source_id: str
    adapter_version: str | None
    selection: dict[str, Any]
    counts: RunCounts
    first_available_at: datetime | None
    last_available_at: datetime | None
    complete_coverage_frontier: datetime | None
    discovery_cursor: str | None
    license_tags: tuple[str, ...]
    raw_captures: tuple[RawCaptureEntry, ...]
    gaps: tuple[Gap, ...]
    extras: dict[str, Any] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        """The plain-JSON form the Record store persists and ``scripts/run-adapter.py`` prints."""
        return {
            "run_id": self.run_id, "source_id": self.source_id,
            "adapter_version": self.adapter_version, "selection": self.selection,
            "counts": asdict(self.counts),
            "first_available_at": _iso(self.first_available_at),
            "last_available_at": _iso(self.last_available_at),
            "complete_coverage_frontier": _iso(self.complete_coverage_frontier),
            "discovery_cursor": self.discovery_cursor,
            "license_tags": list(self.license_tags),
            "raw_captures": [{**asdict(entry), "captured_at": entry.captured_at.isoformat()}
                             for entry in self.raw_captures],
            "gaps": [asdict(gap) for gap in self.gaps],
            "extras": self.extras,
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> AdapterRunManifest:
        """Read back what ``as_json`` wrote."""
        return cls(
            run_id=data["run_id"], source_id=data["source_id"],
            adapter_version=data["adapter_version"], selection=dict(data["selection"]),
            counts=RunCounts(**{**data["counts"],
                                "gaps_by_reason": dict(data["counts"]["gaps_by_reason"])}),
            first_available_at=_instant(data["first_available_at"]),
            last_available_at=_instant(data["last_available_at"]),
            complete_coverage_frontier=_instant(data["complete_coverage_frontier"]),
            discovery_cursor=data["discovery_cursor"],
            license_tags=tuple(data["license_tags"]),
            raw_captures=tuple(RawCaptureEntry(**{**entry, "captured_at": _instant(entry["captured_at"])})
                               for entry in data["raw_captures"]),
            gaps=tuple(Gap(**{**gap, "time_range": _pair(gap["time_range"]),
                              "vintage_range": _pair(gap["vintage_range"])})
                       for gap in data["gaps"]),
            extras=dict(data["extras"]),
        )


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _instant(value: str | None) -> datetime | None:
    return None if value is None else require_utc(datetime.fromisoformat(value), "manifest instant")


def _pair(value: list | tuple | None) -> tuple | None:
    return None if value is None else tuple(value)


@dataclass(frozen=True)
class AdapterRun:
    """One Adapter run: its Records and Gaps, and the rest of what its Manifest declares.

    Source Adapters build it with ``adapters/run_recorder.py``. ``manifest`` derives the counts,
    the coverage window and the license tags from the Records and Gaps, so they cannot disagree.
    A run built directly (a store test) declares no adapter version and no Raw captures.
    """

    run_id: str
    source_id: str
    selection: dict[str, Any]
    records: tuple[Record, ...]
    gaps: tuple[Gap, ...] = ()
    adapter_version: str | None = None
    raw_captures: tuple[RawCaptureEntry, ...] = ()
    expected_records: int | None = None
    duplicate_copies: int = 0
    raw_only_rows: int = 0
    complete_coverage_frontier: datetime | None = None
    discovery_cursor: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.run_id or not self.source_id:
            raise ValueError("AdapterRun requires run_id and source_id")
        if any(record.source_id != self.source_id for record in self.records):
            raise ValueError("AdapterRun cannot mix Source Records")
        if any(gap.source_id != self.source_id for gap in self.gaps):
            raise ValueError("AdapterRun cannot mix Source gaps")
        if self.adapter_version is not None and not self.adapter_version:
            raise ValueError("adapter_version must be nonempty when declared")
        if any(not isinstance(entry, RawCaptureEntry) for entry in self.raw_captures):
            raise TypeError("raw_captures must be RawCaptureEntry values")
        if len({entry.locator for entry in self.raw_captures}) != len(self.raw_captures):
            raise ValueError("each Raw capture is listed once")
        if (self.expected_records is not None and self.expected_records < 0) or min(
                self.duplicate_copies, self.raw_only_rows) < 0:
            raise ValueError("run counts cannot be negative")
        if self.complete_coverage_frontier is not None:
            object.__setattr__(self, "complete_coverage_frontier", require_utc(
                self.complete_coverage_frontier, "complete_coverage_frontier"))
        if self.discovery_cursor is not None and not self.discovery_cursor:
            raise ValueError("discovery_cursor must be nonempty when declared")

    @property
    def manifest(self) -> AdapterRunManifest:
        """The Adapter-run Manifest of this run (everything but the Records themselves)."""
        times = [record.available_at for record in self.records]
        by_reason: dict[str, int] = {}
        for gap in self.gaps:
            by_reason[reason_code(gap.reason)] = by_reason.get(reason_code(gap.reason), 0) + 1
        return AdapterRunManifest(
            run_id=self.run_id, source_id=self.source_id, adapter_version=self.adapter_version,
            selection=self.selection,
            counts=RunCounts(self.expected_records, len(self.records), self.duplicate_copies,
                             self.raw_only_rows, dict(sorted(by_reason.items()))),
            first_available_at=min(times, default=None), last_available_at=max(times, default=None),
            complete_coverage_frontier=self.complete_coverage_frontier,
            discovery_cursor=self.discovery_cursor,
            license_tags=tuple(sorted({record.license_tag for record in self.records})),
            raw_captures=self.raw_captures, gaps=self.gaps, extras=self.extras,
        )
