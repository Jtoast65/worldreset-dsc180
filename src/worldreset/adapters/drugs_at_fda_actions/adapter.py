"""Drugs @ FDA- Applications & Submissions Adapter: turn retained Raw captures into Records (see README.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record  # noqa: F401
from worldreset.core.time_rules import end_of_day  # noqa: F401  (the example in run)

SOURCE_ID = "drugs-at-fda-actions"
ARCHETYPE = "event_tables"
ADAPTER_VERSION = "drugs-at-fda-actions-v1"      # raise it whenever a parsing or time rule changes


class DrugsAtFdaActionsAdapter:
    """Read the Raw captures a selection names and emit Records with explicit gaps."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        # The recorder writes the Adapter-run Manifest (adapters/run_recorder.py): the checksum
        # of every Raw capture loaded through it, counts, coverage window and license tags.
        # Pass expected_records= when the selection names each Record. When it is a range of
        # days, declare them: recorder.window({d.isoformat(): end_of_day(d, zone) for d in days}).
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        # 1. capture = recorder.load(filename) for every Raw capture the selection names; a
        #    missing or changed capture raises: catch it, call recorder.gap(filename, "reason")
        #    and go on.
        # 2. Parse each into a Record and pass it to recorder.record(). available_at is the
        #    evidence-backed instant its information became public (CONTEXT.md,
        #    core/time_rules.py), never your download time; AvailabilityEvidence records how
        #    precise that evidence is and where it is. core/models.py defines both, and
        #    adapters/forecast_news/adapter.py is a real Adapter. A release known to the day:
        #
        #      recorder.record(Record(
        #          # "<source id>:<native id>:<version>": the same in every run, one per version
        #          record_id=f"{SOURCE_ID}:{native_id}:{version}",
        #          source_id=SOURCE_ID, archetype=ARCHETYPE,
        #          logical_key=native_id, vintage_key=version, native_order=None,
        #          available_at=end_of_day(day, "America/New_York"),
        #          availability=AvailabilityEvidence(
        #              "day",                   # precision: "exact", "day" or "month"
        #              "source_declared_time",  # basis: the Source states the time or day;
        #                                       # "direct_public_time": the item's own public
        #                                       # timestamp; "exact_payload_capture": a capture
        #                                       # of these bytes, the last resort
        #              f"{capture.url}#release_date={day}",   # where the evidence is
        #              "America/New_York"),     # source_local_zone: needed for "day" and "month"
        #          payload_kind="release", payload={"text": text},
        #          provenance=capture.as_provenance(),
        #          license_tag="<provider>:<license or terms>:<what the terms ask of its use>"))
        #
        # 3. Record a Gap for everything missing (recorder.raw_only_row for a row you read but
        #    cannot use); never fill, interpolate or backdate. Copies of one native item that
        #    may disagree go through recorder.native_copies(). In a windowed run, name each
        #    Gap's day: recorder.gap(filename, "missing_file", period=day.isoformat()). A Gap
        #    without a period (or a time_range) falls before the whole window, so the run
        #    states no complete-coverage frontier.
        # 4. Return recorder.finish(), on early returns too.
        raise NotImplementedError("parse the Raw captures into Records")
        return recorder.finish()
