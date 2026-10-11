"""A small Raw-capture sample for the fixture image-advisory Adapter (tests only).

``write_sample(raw_root)`` plays the part a real Source's own test file plays for the Source
package contract (``tests/adapters/test_registry.py``): it captures one advisory and its cone
graphic under ``raw_root``, writes ``selection.json`` and returns the selection.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture

BASE_URL = "https://advisories.example/archive/2024/al01/"
ADVISORY = ("ZCZC MIATCPAT1 ALL\nBULLETIN\nPotential Tropical Cyclone One Advisory Number 1\n"
            "400 PM CDT Mon Jun 17 2024\n\n" + "Watches for the Atlantic coast. " * 3)
# A PNG signature and an IHDR chunk header for a 2 x 3 image, then a few more bytes.
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00\x00\x00\x02\x00\x00\x00\x03" + b"more"
CAPTURED_AT = datetime(2026, 9, 30, 1, tzinfo=UTC)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Capture ``one.txt`` (advisory 1) and ``cone.png`` (its graphic); return the selection."""
    raw_root = Path(raw_root)
    record_capture(raw_root, "one.txt", BASE_URL + "one.txt", ADVISORY.encode(), captured_at=CAPTURED_AT)
    record_capture(raw_root, "cone.png", BASE_URL + "cone.png", PNG, captured_at=CAPTURED_AT)
    selection = {"storm_id": "AL012024",
                 "advisories": [{"filename": "one.txt", "number": "1",
                                 "issued_at": "2024-06-17T21:00:00+00:00"}],
                 "graphics": [{"filename": "cone.png", "graphic_type": "cone", "advisory_number": "1"}]}
    (raw_root / "selection.json").write_text(json.dumps(selection))
    return selection
