"""Rows of a table that a Source publishes only as whole snapshots: their versions and deletions.

Some Sources can be read only as complete copies of a table taken at known times: a leaderboard
page each week, a registry dump each month, Wayback captures of a list. A row's history is then
the run of snapshots it appears in. ``changes`` walks the snapshots in time order and reports,
for each, the rows that are new or changed (a new version of the row) and the rows that are gone
(a deletion). The Adapter turns a version into a Record of its own and a deletion into a
tombstone (``tombstone`` below; ``worldreset.core.models.TOMBSTONE``), so that a search at a
time after the deletion no longer shows the row while a search before it still does.

Rules the Adapter keeps:

- Pass only complete snapshots. A capture that failed, was cut short or is unreadable is a Gap,
  never a snapshot: an incomplete snapshot would delete every row it misses.
- A snapshot left out (a Gap) is simply skipped: a row missing from the next good snapshot is
  deleted at that snapshot's time, later than the truth and never earlier.
- Versions and tombstones of a row share its ``logical_key``, and their ``native_order`` is the
  snapshot's ``order``, so the later snapshot's Record supersedes the earlier one. Give
  ``order`` one type for the whole Source: a date string ("2025-03-01"), a capture timestamp
  ("20250301120000") or an integer.
- The Source's ``SPEC`` declares ``"versions": "replace"``: only replaced versions are hidden.
- Store the snapshot a row's value comes from as ``since``, not ``snapshot``: a row unchanged in
  later snapshots keeps the first one, so a field named after "the snapshot" would read as the
  board's date. Say in the catalog ``purpose`` that a search shows the board as of the latest
  visible snapshot and that ``until`` gives an earlier day's board; filtering on ``since`` finds
  only the rows that changed in that snapshot.

    rows = {"model-x": {"model": "model-x", "score": 1287}, ...}
    snapshot = Snapshot("2025-03-01", "2025-03-01", available_at, availability, provenance, rows)
    for change in changes(snapshots):
        if change.deleted:
            recorder.record(tombstone(SOURCE_ID, ARCHETYPE, change.key, change.snapshot, LICENSE_TAG))
        else:
            recorder.record(Record(..., logical_key=change.key, native_order=change.snapshot.order,
                                   available_at=change.snapshot.available_at, payload=dict(change.row)))
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from worldreset.core.models import TOMBSTONE, AvailabilityEvidence, Record


@dataclass(frozen=True)
class Snapshot:
    """One complete copy of the table.

    ``vintage_key`` names the snapshot (its date or capture time); ``order`` sorts snapshots and
    becomes every one of its Records' ``native_order``; ``available_at``, ``availability`` and
    ``provenance`` are those of the snapshot itself; ``rows`` maps each row's key to its values.
    """

    vintage_key: str
    order: int | str
    available_at: datetime
    availability: AvailabilityEvidence
    provenance: Mapping[str, Any]
    rows: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class Change:
    """A row that is new or changed in ``snapshot`` (``row`` holds its values), or gone from it
    (``deleted``; ``row`` is None)."""

    key: str
    snapshot: Snapshot
    row: Mapping[str, Any] | None

    @property
    def deleted(self) -> bool:
        return self.row is None


def changes(snapshots: Iterable[Snapshot]) -> Iterator[Change]:
    """The changes of each snapshot against the rows standing before it, in snapshot order.

    A row is reported when it first appears, when its values differ from its last reported
    values, and when it comes back after a deletion; a row present before and missing now is
    reported deleted, once. The first snapshot reports every row it holds. Snapshots must come
    with strictly increasing ``order`` and non-decreasing ``available_at``.
    """
    standing: dict[str, Mapping[str, Any]] = {}
    previous: Snapshot | None = None
    for snapshot in snapshots:
        if previous is not None:
            if type(snapshot.order) is not type(previous.order) or not snapshot.order > previous.order:
                raise ValueError(f"snapshot {snapshot.vintage_key!r} does not come after "
                                 f"{previous.vintage_key!r}: orders must increase, with one type")
            if snapshot.available_at < previous.available_at:
                raise ValueError(f"snapshot {snapshot.vintage_key!r} opens before {previous.vintage_key!r}")
        for key in sorted(snapshot.rows):
            row = snapshot.rows[key]
            if standing.get(key) != row:
                yield Change(key, snapshot, row)
        for key in sorted(set(standing) - set(snapshot.rows)):
            yield Change(key, snapshot, None)
        standing = dict(snapshot.rows)
        previous = snapshot


def tombstone(source_id: str, archetype: str, logical_key: str, snapshot: Snapshot, license_tag: str,
              *, payload: Mapping[str, Any] | None = None) -> Record:
    """The Record saying ``logical_key`` is gone from ``snapshot`` on.

    ``payload`` may carry the values of the Source's version fields (for example
    ``{"since": "2025-03-01"}``), so that a filter naming the snapshot finds the deletion too;
    it holds no text.
    """
    return Record(
        record_id=f"{source_id}:{logical_key}:deleted:{snapshot.vintage_key}", source_id=source_id,
        archetype=archetype, logical_key=logical_key, vintage_key=f"deleted:{snapshot.vintage_key}",
        native_order=snapshot.order, available_at=snapshot.available_at,
        availability=snapshot.availability, payload_kind=TOMBSTONE, payload=dict(payload or {}),
        provenance=dict(snapshot.provenance), license_tag=license_tag)
