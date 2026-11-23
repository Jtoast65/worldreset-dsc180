"""Fixture Source (tests only): a leaderboard published only as whole snapshots, shown as a table.

One Record per row version: a row that is new or changed in a snapshot, and a tombstone for a row
a snapshot no longer holds (``worldreset/adapters/snapshot_rows.py``). Versions ``replace`` and
are named by ``since``, the snapshot from which a row holds its value (a row unchanged in later
snapshots keeps it); ``score`` is an integer filter. It has a small Adapter and
``sample.py``: the example for Sources that publish whole snapshots of a table. See
``tests/fixture_sources``.
"""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    return f"{p.get('model')} on the leaderboard: score {p.get('score')} since the snapshot of {p.get('since')}"


SPEC = SourceSpec(
    source_id="fixture-snapshot-table",
    adapter="FixtureSnapshotTableAdapter",
    catalog={
        "name": "Fixture leaderboard snapshots (tests only)",
        "topics": ["fixture", "table", "leaderboard", "snapshot"],
        "purpose": "Model scores on a weekly leaderboard: the board as of the latest snapshot "
                   "visible; for the board of an earlier day, search with until set to that day.",
        "fields": {"model": field("string", "Model name", match="contains"),
                   "since": field("string", "Snapshot (YYYY-MM-DD) from which the row holds this value",
                                  fmt="date"),
                   "score": field("integer", "Leaderboard score")},
        "time_semantics": "Each snapshot is visible at its publication time; a row gone from a "
                          "snapshot is hidden from that time on.",
        "versions": "replace", "version_fields": ["since"], "form": "table",
        "vertical": "records",              # a leaderboard week by week, as chart weeks
        "naming": {"key": ["model"], "label": "{model}"},
        "table": {"columns": [("model", "model"), ("score", "score"), ("since", "since")],
                  "constants": [], "order": ["model"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
