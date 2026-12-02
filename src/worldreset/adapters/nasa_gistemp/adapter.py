"""NASA GISTEMP: the global land-ocean temperature anomaly of every month, in every vintage
(see README.md).

The copies of the table (Wayback copies of the v4 txt and csv, of the v3 txt before the first v4
copy, and today's files) are read in capture order. A copy's vintage is its latest month with a
value. The first copy held is the starting state: each of its months is a Record opening at its
capture time. After it, a month is a Record when its value differs from the last one held (or it
is new):

- in the first copy of a new vintage V, the Record opens at V's release time from the latest
  copy of release_dates.html that names it, unless a copy taken after that time still lacks V
  (or the page says postponed or names none), when it opens at this copy's capture time;
- in a later copy of the same vintage (a correction), at that copy's capture time.

A month that first appears in the copy of a later vintage had no copy of its own release: its
first print is a Gap, and its value is a Record of the later vintage.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.nasa_gistemp import tables
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "nasa-gistemp"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "nasa-gistemp-v1"      # raise it whenever a parsing or time rule changes
ZONE = tables.ZONE
LICENSE_TAG = "nasa:us-government-public-domain:cite-gistemp-team"
Precision = Literal["exact", "day"]
UNIT = "degrees Celsius, anomaly from the 1951-1980 mean"


@dataclass(frozen=True)
class Copy:
    kind: str                   # v4_txt, v4_csv, v3_txt
    capture: CapturedArtifact
    seen: datetime
    values: dict[str, int]
    sources: str | None

    @property
    def vintage(self) -> str:
        return tables.latest(self.values)


class NasaGistempAdapter:
    """One ``anomaly`` Record per month and vintage in which its value changed."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.end = end_of_day(date.fromisoformat(self.selection["end_day"]), ZONE)
        self.months = set(self.selection.get("months") or [])

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.selection["end_day"])
        copies = self._copies(recorder)
        if not copies:
            recorder.gap(None, "no_table_copy")
            return recorder.finish()
        releases = self._releases(recorder)
        held: dict[str, int] = {}
        vintage = None
        for index, copy in enumerate(copies):
            if copy.seen > self.end:
                break
            first_of_vintage = vintage is None or copy.vintage > vintage
            opens, evidence = copy.seen, self._copy_evidence(copy)
            version = copy.vintage if first_of_vintage else f"{copy.vintage}@{copy.seen:%Y%m%d%H%M%S}"
            if vintage is not None and first_of_vintage:
                release = releases.get(copy.vintage)
                lacking = [c for c in copies[:index] if release and c.seen > release[0]]
                if release and release[0] <= copy.seen and not lacking:
                    opens = release[0]
                    evidence = AvailabilityEvidence(
                        release[1], "source_declared_time",
                        f"{release[2]}#release={copy.vintage};copy={copy.capture.url}",
                        ZONE)
                for month in sorted(set(copy.values) - set(held)):
                    if month > vintage and month < copy.vintage and self._wanted(month):
                        recorder.gap(copy.capture.locator, f"first_print_not_held:{month}")
            for month, value in sorted(copy.values.items()):
                if held.get(month) == value or not self._wanted(month):
                    continue
                recorder.record(self._record(month, value, version, opens, evidence, copy))
            held.update(copy.values)
            vintage = max(vintage or copy.vintage, copy.vintage)
        return recorder.finish()

    def _wanted(self, month: str) -> bool:
        return not self.months or month in self.months

    def _copies(self, recorder: RunRecorder) -> list[Copy]:
        named = [(entry["kind"], entry["file"], True) for entry in self.selection.get("copies", [])]
        named += [(kind, locator, False) for kind, locator in self.selection["today"].items()
                  if kind != "release_dates"]
        found: list[Copy] = []
        for kind, locator, archived in named:
            try:
                capture = recorder.load(locator)
                body = read_copy(recorder.load, locator) if archived else capture.path.read_bytes()
                text = body.decode("utf-8", errors="replace")
                values = tables.read_csv(text) if kind.endswith("csv") else tables.read_txt(text)
            except (OSError, ValueError) as error:
                recorder.gap(locator, f"table_unreadable:{kind}:{type(error).__name__}")
                continue
            seen = copy_time(capture.url) if archived else capture.captured_at
            found.append(Copy(kind, capture, seen, values,
                              None if kind.endswith("csv") else tables.sources_line(text)))
        # The v3 table is read only before the first v4 copy.
        first_v4 = min((c.seen for c in found if c.kind.startswith("v4")), default=None)
        found = [c for c in found if c.kind != "v3_txt" or first_v4 is None or c.seen < first_v4]
        return sorted(found, key=lambda c: (c.seen, c.kind))

    def _releases(self, recorder: RunRecorder) -> dict[str, tuple[datetime, Precision, str]]:
        """{vintage: (release time, precision, the page copy's URL)}, later copies overriding
        earlier ones; a release a later copy marks postponed is dropped."""
        pages: list[tuple[datetime, CapturedArtifact, bool]] = []
        for locator in self.selection.get("release_dates", []):
            try:
                capture = recorder.load(locator)
                pages.append((copy_time(capture.url), capture, True))
            except (OSError, ValueError):
                recorder.gap(locator, "release_dates_unavailable")
        try:
            capture = recorder.load(self.selection["today"]["release_dates"])
            pages.append((capture.captured_at, capture, False))
        except (OSError, ValueError, KeyError):
            recorder.gap(None, "release_dates_unavailable:today")
        found: dict[str, tuple[datetime, Precision, str]] = {}
        for _, capture, archived in sorted(pages, key=lambda page: page[0]):
            body = read_copy(recorder.load, capture.locator) if archived else capture.path.read_bytes()
            for month, release in tables.release_times(body.decode("utf-8", errors="replace")).items():
                if release is None:
                    found.pop(month, None)
                else:
                    found[month] = (release[0], release[1], capture.url)
        return found

    @staticmethod
    def _copy_evidence(copy: Copy) -> AvailabilityEvidence:
        return AvailabilityEvidence("exact", "exact_payload_capture",
                                    f"{copy.capture.url}#sha256={copy.capture.sha256}", ZONE)

    @staticmethod
    def _record(month: str, value: int, version: str, opens: datetime,
                evidence: AvailabilityEvidence, copy: Copy) -> Record:
        return Record(
            record_id=f"{SOURCE_ID}:{month}:{version}",
            source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=month, vintage_key=version, native_order=None,
            available_at=opens, availability=evidence,
            payload_kind="anomaly",
            payload={"month": month, "vintage": version, "anomaly_c": value / 100,
                     "anomaly_centi_c": value, "table": copy.kind.split("_")[0],
                     "file": "csv" if copy.kind.endswith("csv") else "txt",
                     "sources": copy.sources, "unit": UNIT,
                     "series": "GLOBAL Land-Ocean Temperature Index (GISTEMP)"},
            provenance=copy.capture.as_provenance(), license_tag=LICENSE_TAG)
