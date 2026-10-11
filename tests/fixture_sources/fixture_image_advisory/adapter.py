"""The fixture image-advisory Adapter (tests only): advisories and their PNG graphics.

The selection names everything; nothing is discovered:

    {"storm_id": "AL012024",
     "advisories": [{"filename": "one.txt", "number": "1", "issued_at": "2024-06-17T21:00:00+00:00"}],
     "graphics": [{"filename": "cone.png", "graphic_type": "cone", "advisory_number": "1"}]}

- An advisory capture is UTF-8 text; it is visible at the issue time its selection entry gives,
  and its storm name is the one its own heading line gives ("<name> Advisory Number <n>").
- A graphic is a PNG; it is visible 15 minutes after its advisory's issue time when that
  advisory is in the same run, otherwise at its own capture. Its Record is an image whose
  ``attachment`` lists the capture's locator, digest and size, which publication checks before it
  copies the bytes.

A capture that is missing, changed or malformed is a Gap, as in every Adapter (RunRecorder).
"""

from __future__ import annotations

import re
import struct
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

SOURCE_ID = "fixture-image-advisory"
ARCHETYPE = "timestamped_advisory_plus_image"
LICENSE_TAG = "fixture"
ADAPTER_VERSION = "fixture-image-advisory-v1"
GRAPHIC_LAG = timedelta(minutes=15)
_STORM_NAME = re.compile(r"(?im)^[ \t]*(\S.*?)[ \t]+Advisory[ \t]+Number[ \t]+\d")


def _png_dimensions(raw: bytes) -> tuple[int, int]:
    if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) < 24 or raw[12:16] != b"IHDR":
        raise ValueError("graphic is not a PNG with IHDR")
    return struct.unpack(">II", raw[16:24])


class FixtureImageAdvisoryAdapter:
    """One Record per selected advisory and graphic."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        storm_id = self.selection["storm_id"]
        advisories = self.selection.get("advisories", [])
        graphics = self.selection.get("graphics", [])
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, expected_records=len(advisories) + len(graphics),
                               discovery_cursor=storm_id)
        issued: dict[str, datetime] = {}           # advisory number -> its issue time (UTC)
        for item in advisories:
            try:
                artifact = recorder.load(item["filename"])
                text = artifact.path.read_bytes().decode("utf-8")
                number = str(item["number"]).upper()
                declared_at = datetime.fromisoformat(item["issued_at"]).astimezone(UTC)
                name = _STORM_NAME.search(text)
                record = Record(
                    record_id=f"{SOURCE_ID}:{storm_id}:public:{number}", source_id=SOURCE_ID,
                    archetype=ARCHETYPE, logical_key=f"{storm_id}:public:{number}",
                    vintage_key=f"{number}:issued:{declared_at.isoformat()}", native_order=100,
                    available_at=declared_at,
                    availability=AvailabilityEvidence("exact", "source_declared_time",
                                                      f"{artifact.locator}#sha256={artifact.sha256}"),
                    payload_kind="document",
                    payload={"storm_id": storm_id, "storm_name": " ".join(name.group(1).split()) if name else None,
                             "advisory_number": number, "advisory_type": "public", "corrected": False,
                             "declared_issued_at": declared_at.isoformat(), "text": text},
                    provenance=artifact.as_provenance(), license_tag=LICENSE_TAG)
            except (OSError, ValueError, KeyError, TypeError) as error:
                recorder.gap(item.get("filename"), f"advisory_invalid:{error}")
            else:
                issued.setdefault(number, declared_at)
                recorder.record(record)
        for item in graphics:
            try:
                artifact = recorder.load(item["filename"])
                width, height = _png_dimensions(artifact.path.read_bytes())
                number, graphic_type = str(item["advisory_number"]).upper(), str(item["graphic_type"])
                key = f"{storm_id}:{graphic_type}:{number}"
                available_at = issued[number] + GRAPHIC_LAG if number in issued else artifact.captured_at
                record = Record(
                    record_id=f"{SOURCE_ID}:{key}:{artifact.sha256[:16]}", source_id=SOURCE_ID,
                    archetype=ARCHETYPE, logical_key=key, vintage_key=artifact.sha256, native_order=None,
                    available_at=available_at,
                    availability=AvailabilityEvidence("exact", "source_declared_time",
                                                      f"{artifact.locator}#sha256={artifact.sha256}"),
                    payload_kind="image",
                    payload={"storm_id": storm_id, "graphic_type": graphic_type, "advisory_number": number,
                             "attachment": {"raw_locator": artifact.locator, "sha256": artifact.sha256,
                                            "bytes": artifact.size, "media_type": "image/png",
                                            "width": width, "height": height}},
                    provenance=artifact.as_provenance(), license_tag=LICENSE_TAG)
            except (OSError, ValueError, KeyError, TypeError) as error:
                recorder.gap(item.get("filename"), f"graphic_invalid:{error}")
            else:
                recorder.record(record)
        return recorder.finish()
