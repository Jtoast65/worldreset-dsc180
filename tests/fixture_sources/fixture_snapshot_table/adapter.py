"""The fixture snapshot-table Adapter (tests only): a leaderboard read as whole weekly snapshots.

The selection names every snapshot; nothing is discovered:

    {"board": "arena", "snapshots": [{"filename": "2025-01-05.json", "date": "2025-01-05",
                                      "published_at": "2025-01-05T18:00:00+00:00"}, ...]}

Each capture is a JSON list of rows ``{"model": ..., "score": ...}``. A snapshot is visible at its
``published_at``. ``snapshot_rows.changes`` turns the snapshots into row versions and deletions:
a row's Record opens at the first snapshot that shows its values, and a row a snapshot no longer
holds gets a tombstone at that snapshot. A capture that is missing or unreadable is a Gap and is
left out of the comparison, so it deletes nothing.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Snapshot, changes, tombstone
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

SOURCE_ID = "fixture-snapshot-table"
ARCHETYPE = "web_page_snapshots"
LICENSE_TAG = "fixture"
ADAPTER_VERSION = "fixture-snapshot-table-v1"


class FixtureSnapshotTableAdapter:
    """One Record per row version and per deletion across the selected snapshots."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def _snapshots(self, recorder: RunRecorder) -> list[Snapshot]:
        """The readable snapshots in date order; every other one is a Gap."""
        out = []
        for item in sorted(self.selection.get("snapshots", []), key=lambda item: item["date"]):
            try:
                artifact = recorder.load(item["filename"])
                rows = json.loads(artifact.path.read_bytes())
                published = datetime.fromisoformat(item["published_at"]).astimezone(UTC)
                out.append(Snapshot(
                    vintage_key=item["date"], order=item["date"], available_at=published,
                    availability=AvailabilityEvidence("exact", "source_declared_time",
                                                      f"{artifact.locator}#sha256={artifact.sha256}"),
                    provenance=artifact.as_provenance(),
                    rows={str(row["model"]): {"model": str(row["model"]), "score": int(row["score"])}
                          for row in rows}))
            except (OSError, ValueError, KeyError, TypeError) as error:
                recorder.gap(item.get("filename"), f"snapshot_invalid:{error}")
        return out

    def run(self, *, run_id: str) -> AdapterRun:
        board = self.selection["board"]
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, expected_records=None, discovery_cursor=board)
        for change in changes(self._snapshots(recorder)):
            snapshot, key = change.snapshot, f"{board}:{change.key}"
            if change.deleted:
                recorder.record(tombstone(SOURCE_ID, ARCHETYPE, key, snapshot, LICENSE_TAG,
                                          payload={"snapshot": snapshot.vintage_key}))
                continue
            recorder.record(Record(
                record_id=f"{SOURCE_ID}:{key}:{snapshot.vintage_key}", source_id=SOURCE_ID,
                archetype=ARCHETYPE, logical_key=key, vintage_key=snapshot.vintage_key,
                native_order=snapshot.order, available_at=snapshot.available_at,
                availability=snapshot.availability, payload_kind="row",
                payload={**change.row, "snapshot": snapshot.vintage_key},
                provenance=dict(snapshot.provenance), license_tag=LICENSE_TAG))
        return recorder.finish()
