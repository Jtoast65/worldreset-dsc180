"""A small Raw-capture sample for the fixture snapshot-table Adapter (tests only).

Three weekly snapshots of one leaderboard: ``model-a`` and ``model-b`` on 5 January; on 12
January ``model-b`` scores higher and ``model-a`` is gone (a tombstone); on 19 January
``model-a`` is back and ``model-c`` is new.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture

BASE_URL = "https://leaderboard.example/arena/"
CAPTURED_AT = datetime(2026, 9, 30, 1, tzinfo=UTC)
SNAPSHOTS = {
    "2025-01-05": [{"model": "model-a", "score": 1200}, {"model": "model-b", "score": 1180}],
    "2025-01-12": [{"model": "model-b", "score": 1215}],
    "2025-01-19": [{"model": "model-a", "score": 1190}, {"model": "model-b", "score": 1215},
                   {"model": "model-c", "score": 1230}],
}


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Capture the three snapshots; return the selection."""
    raw_root = Path(raw_root)
    entries = []
    for date, rows in SNAPSHOTS.items():
        filename = f"{date}.json"
        record_capture(raw_root, filename, BASE_URL + filename, json.dumps(rows).encode(),
                       captured_at=CAPTURED_AT)
        entries.append({"filename": filename, "date": date, "published_at": f"{date}T18:00:00+00:00"})
    selection = {"board": "arena", "snapshots": entries}
    (raw_root / "selection.json").write_text(json.dumps(selection))
    return selection
