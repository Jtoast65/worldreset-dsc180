"""Reddit submissions from Arctic Shift archive API pages (see README.md).

One Record per submission of the selected subreddits and UTC days, as the archive captured it:
the text as posted, visible from ``created_utc``, or the version after the last edit, visible
from the edit time. The pages, the time rule, the gone rules and the payload allowlist are
shared with ``reddit-comment-bundles`` and live in ``worldreset.adapters._reddit``; this module
only turns each archived submission into its Record.

A selection names subreddits and a range of UTC days, or a list of such ``parts``
(``_reddit/selection.py``). Each (subreddit, day) is one stream of API pages saved by
``acquire.py`` as ``submissions/<subreddit>/<day>/page-NNNN.json``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters._reddit import LICENSE_TAG
from worldreset.adapters._reddit.items import ArchivedItem
from worldreset.adapters._reddit.pages import read_streams
from worldreset.adapters._reddit.selection import one_window, read_selection
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "reddit-submissions"
ARCHETYPE = "text_documents"
# Raise it whenever a parsing or time rule changes.
ADAPTER_VERSION = "reddit-submissions-arctic-shift-v1"
KIND = "submission"


class RedditSubmissionsAdapter:
    """Read the selected subreddit-days' submission pages and emit one Record per submission."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.streams = read_selection(self.selection)
        self.days = sorted({day for day, _ in self.streams})

    def run(self, *, run_id: str) -> AdapterRun:
        # How many submissions a day holds is unknown until its pages are read: no expected
        # count. The discovery cursor is the last selected day; the next discovery starts after it.
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.days[-1].isoformat())
        if one_window(self.streams):
            recorder.window({day.isoformat(): end_of_day(day, "UTC") for day in self.days})
        items, tally = read_streams(recorder, KIND, self.streams)
        for item in items:
            recorder.record(submission_record(item))
            if item.payload["edited_at"]:
                tally.edited.add(item.fullname)
        return recorder.finish(extras=tally.extras())


def submission_record(item: ArchivedItem) -> Record:
    """One archived submission as its Record: one per version, ``<fullname>:<vintage>``."""
    return Record(
        record_id=f"{SOURCE_ID}:{item.fullname}:{item.vintage}", source_id=SOURCE_ID,
        archetype=ARCHETYPE, logical_key=item.fullname, vintage_key=item.vintage,
        native_order=item.version, available_at=item.available_at,
        availability=AvailabilityEvidence("exact", "source_declared_time", item.reference),
        payload_kind=KIND, payload=item.payload, provenance=item.capture.as_provenance(),
        license_tag=LICENSE_TAG,
    )
