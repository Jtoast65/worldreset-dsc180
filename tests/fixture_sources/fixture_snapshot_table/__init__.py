"""Fixture Source (tests only): a leaderboard published only as whole snapshots, shown as a table.

One Record per row version: a row that is new or changed in a snapshot, and a tombstone for a row
a snapshot no longer holds (``worldreset/adapters/snapshot_rows.py``). Versions ``replace`` and
are named by ``snapshot``; ``score`` is an integer filter. It has a small Adapter and
``sample.py``: the example for Sources that publish whole snapshots of a table. See
``tests/fixture_sources``.
"""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    return f"{p.get('model')} on the leaderboard of {p.get('snapshot')}: score {p.get('score')}"


SPEC = SourceSpec(
    source_id="fixture-snapshot-table",
    adapter="FixtureSnapshotTableAdapter",
    catalog={
        "name": "Fixture leaderboard snapshots (tests only)",
        "topics": ["fixture", "table", "leaderboard", "snapshot"],
        "purpose": "Model scores on a leaderboard, as each weekly snapshot showed them.",
        "fields": {"model": field("string", "Model name", match="contains"),
                   "snapshot": field("string", "Snapshot date YYYY-MM-DD", fmt="date"),
                   "score": field("integer", "Leaderboard score")},
        "time_semantics": "Each snapshot is visible at its publication time; a row gone from a "
                          "snapshot is hidden from that time on.",
        "versions": "replace", "version_fields": ["snapshot"], "form": "table",
        "table": {"columns": [("model", "model"), ("score", "score"), ("snapshot", "snapshot")],
                  "constants": [], "order": ["model"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
