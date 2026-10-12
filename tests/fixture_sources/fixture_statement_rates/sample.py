"""A small Raw-capture sample for the fixture statement-rates Adapter (tests only).

Two meetings: on 18 December 2024 the range is lowered to 4-1/4 to 4-1/2 percent; on 29 January
2025 it is kept there. Each statement is released at 14:00 New York time (19:00 UTC).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture

BASE_URL = "https://bank.example/statements/"
CAPTURED_AT = datetime(2026, 9, 30, 1, tzinfo=UTC)
STATEMENTS = {
    "2024-12-18": ("In support of its goals, the Committee decided to lower the target range for the "
                   "federal funds rate by 1/4 percentage point to 4-1/4 to 4-1/2 percent. Inflation "
                   "has made progress toward the Committee's 2 percent objective but remains elevated."),
    "2025-01-29": ("In support of its goals, the Committee decided to maintain the target range for the "
                   "federal funds rate at 4-1/4 to 4-1/2 percent. The unemployment rate has stabilized "
                   "at a low level in recent months, and labor market conditions remain solid."),
}


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Capture both statements; return the selection."""
    raw_root = Path(raw_root)
    meetings = []
    for date, text in STATEMENTS.items():
        filename = f"{date}.txt"
        record_capture(raw_root, filename, BASE_URL + filename, text.encode(), captured_at=CAPTURED_AT)
        meetings.append({"filename": filename, "date": date, "released_at": f"{date}T19:00:00+00:00"})
    selection = {"meetings": meetings}
    (raw_root / "selection.json").write_text(json.dumps(selection))
    return selection
