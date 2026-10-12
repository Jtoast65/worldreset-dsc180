"""The fixture statement-rates Adapter (tests only): one statement and one decision row a meeting.

The selection names every meeting; nothing is discovered:

    {"meetings": [{"filename": "2024-12-18.txt", "date": "2024-12-18",
                   "released_at": "2024-12-18T19:00:00+00:00"}, ...]}

Each capture is the statement's text. Its Record (``statement``) and the decision read from it
(``rate_decision``: the target range it states) are both visible at the release time. A capture
that is missing, unreadable or states no range is a Gap.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

SOURCE_ID = "fixture-statement-rates"
ARCHETYPE = "text_documents"
LICENSE_TAG = "fixture"
ADAPTER_VERSION = "fixture-statement-rates-v1"
# "... the target range for the federal funds rate [by 1/4 percentage point] to|at 4-1/4 to 4-1/2 percent"
_RANGE = re.compile(r"target range for the federal funds rate\b.*?\b(?:at|to) (\d[\d/-]*) to (\d[\d/-]*) percent")


def _percent(text: str) -> float:
    """"4-1/4" -> 4.25, "4" -> 4.0."""
    whole, _, fraction = text.partition("-")
    return float(int(whole) + (Fraction(fraction) if fraction else 0))


class FixtureStatementRatesAdapter:
    """Two Records per selected meeting: its statement and its rate decision."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        meetings = self.selection.get("meetings", [])
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, expected_records=2 * len(meetings))
        for item in meetings:
            try:
                artifact = recorder.load(item["filename"])
                text = artifact.path.read_bytes().decode("utf-8")
                found = _RANGE.search(" ".join(text.split()))
                if not found:
                    raise ValueError("no target range stated")
                released = datetime.fromisoformat(item["released_at"]).astimezone(UTC)
                meeting = item["date"]
                evidence = AvailabilityEvidence("exact", "source_declared_time",
                                                f"{artifact.locator}#sha256={artifact.sha256}")
                common = {"source_id": SOURCE_ID, "archetype": ARCHETYPE, "native_order": None,
                          "available_at": released, "availability": evidence,
                          "provenance": artifact.as_provenance(), "license_tag": LICENSE_TAG}
                statement = Record(record_id=f"{SOURCE_ID}:{meeting}:statement", logical_key=f"{meeting}:statement",
                                   vintage_key=meeting, payload_kind="statement",
                                   payload={"meeting": meeting, "text": text}, **common)
                decision = Record(record_id=f"{SOURCE_ID}:{meeting}:decision", logical_key=f"{meeting}:decision",
                                  vintage_key=meeting, payload_kind="rate_decision",
                                  payload={"meeting": meeting, "lower": _percent(found.group(1)),
                                           "upper": _percent(found.group(2))}, **common)
            except (OSError, ValueError, KeyError, TypeError) as error:
                recorder.gap(item.get("filename"), f"statement_invalid:{error}")
            else:
                recorder.record(statement)
                recorder.record(decision)
        return recorder.finish()
