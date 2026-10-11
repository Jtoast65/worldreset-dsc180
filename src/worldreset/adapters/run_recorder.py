"""Record one Source Adapter run and build its Adapter-run Manifest.

A Source Adapter creates a ``RunRecorder`` with its Source id and adapter version, loads its Raw
captures through it, hands it every Record and Gap, and returns ``recorder.finish()`` (on an
early failure too). The recorder keeps the bookkeeping every Source needs in one place:

- the checksum of every Raw capture the run read, in one shape (``RawCaptureEntry``);
- the standard counts: expected, emitted, duplicate copies, raw-only rows, Gaps by reason;
- the coverage window and license tags, derived from the Records (``AdapterRun.manifest``);
- the conflicting-duplicate rule for items with a native identity (``native_copies``);
- the complete-coverage frontier of a selection that is one contiguous time window (``window``).

Parsing and time rules stay in each Source Adapter.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any, Generic, TypeVar

from worldreset.adapters.capture import CapturedArtifact, load_capture
from worldreset.core.models import AdapterRun, Gap, RawCaptureEntry, Record, require_utc

T = TypeVar("T")

CONFLICTING_NATIVE_IDENTITY = "conflicting_native_identity"


class RunRecorder:
    """Collects one run's Raw captures, Records and Gaps; ``finish`` returns the ``AdapterRun``."""

    def __init__(self, source_id: str, adapter_version: str, *, run_id: str,
                 selection: Mapping[str, Any], raw_root: Path | None = None,
                 expected_records: int | None = None,
                 discovery_cursor: str | None = None) -> None:
        """Declare the run: what the selection asks for is known before any capture is read.

        ``expected_records`` is how many Records the selection names, when that is known.
        ``discovery_cursor`` is the opaque, Source-specific position where the next discovery
        run resumes (the last selected day or edition). It says where the selection ends, not
        that the run succeeded: the Gaps and the frontier say that.
        """
        if not adapter_version:
            raise ValueError("a Source Adapter declares its adapter version")
        self.source_id = source_id
        self.adapter_version = adapter_version
        self.run_id = run_id
        self.selection = dict(selection)
        self.raw_root = None if raw_root is None else Path(raw_root)
        self.expected_records = expected_records
        self.discovery_cursor = discovery_cursor
        self._captures: dict[str, RawCaptureEntry] = {}
        self._records: dict[str, Record] = {}
        self._gaps: list[Gap] = []
        # The period each Gap, or each dropped conflicting copy, falls in (None: no period).
        self._blocks: list[str | None] = []
        self._periods: dict[str, datetime] | None = None
        self._duplicates = 0
        self._raw_only = 0
        self._finished = False

    # --- Raw captures ----------------------------------------------------------------------

    def load(self, filename: str) -> CapturedArtifact:
        """``load_capture`` a file under the raw root and list its checksum in the Manifest.

        A missing or changed capture raises as ``load_capture`` does; the Adapter turns that
        into a Gap.
        """
        if self.raw_root is None:
            raise ValueError("RunRecorder needs raw_root to load captures")
        return self.capture(load_capture(self.raw_root, filename))

    def capture(self, artifact: CapturedArtifact) -> CapturedArtifact:
        """List a Raw capture the run read and verified some other way (a bulk-manifest file)."""
        entry = RawCaptureEntry(artifact.locator, artifact.sha256, artifact.size,
                                artifact.captured_at, artifact.url, artifact.content_type)
        listed = self._captures.setdefault(entry.locator, entry)
        if listed != entry:
            raise ValueError(f"Raw capture {entry.locator} changed during the run")
        return artifact

    # --- Records and Gaps ------------------------------------------------------------------

    def record(self, record: Record) -> None:
        """Emit one Record. Repeating an identical Record collapses it into one copy."""
        if record.source_id != self.source_id:
            raise ValueError(f"Record of {record.source_id} in a {self.source_id} run")
        prior = self._records.get(record.record_id)
        if prior is None:
            self._records[record.record_id] = record
        elif prior == record:
            self._duplicates += 1
        else:
            raise ValueError(f"two different Records share record_id {record.record_id}; "
                             "copies of one native item go through native_copies()")

    def gap(self, locator: str | None, reason: str, *,
            time_range: tuple[str | None, str | None] | None = None,
            vintage_range: tuple[str | None, str | None] | None = None,
            period: str | None = None) -> None:
        """Record an explicit Gap: something the selection asks for that the run cannot emit.

        ``reason`` is ``<code>`` or ``<code>:<detail>``. In a windowed run (``window``) the Gap
        falls in the period named by ``period``, else by the start of ``time_range``; naming a
        period the window does not declare is an error.
        """
        self._gaps.append(Gap(self.source_id, locator, reason, time_range=time_range,
                              vintage_range=vintage_range))
        self._block(_period_of(time_range, period))

    def raw_only_row(self, locator: str | None, reason: str, *,
                     time_range: tuple[str | None, str | None] | None = None,
                     vintage_range: tuple[str | None, str | None] | None = None,
                     period: str | None = None) -> None:
        """A row of a tabular or paged Raw capture that was read but becomes no Record."""
        self._raw_only += 1
        self.gap(locator, reason, time_range=time_range, vintage_range=vintage_range,
                 period=period)

    def native_copies(self) -> NativeCopies[Any]:
        """A collection that applies the conflicting-duplicate rule to one kind of native item."""
        return NativeCopies(self)

    # --- coverage --------------------------------------------------------------------------

    def window(self, periods: Mapping[str, datetime]) -> None:
        """Declare that the selection is one contiguous time window made of these periods.

        Each period (a day) maps its key to the last instant a Record of it can become
        available, in ascending order. Only such a run states a complete-coverage frontier: the
        end of the last period before the first one any Gap falls in (a Gap that names no period
        falls before them all), and never later than the earliest capture the run read, since
        nothing published after that moment can be in it. A run that read no capture states none.
        """
        ends = [require_utc(end, "period end") for end in periods.values()]
        if not ends or any(later <= earlier for earlier, later in pairwise(ends)):
            raise ValueError("a window needs periods with strictly ascending ends")
        self._periods = dict(zip(periods, ends))
        for period in self._blocks:
            self._check_period(period)

    def _block(self, period: str | None) -> None:
        """Hold the frontier before ``period`` (before every period when it is None)."""
        self._check_period(period)
        self._blocks.append(period)

    def _check_period(self, period: str | None) -> None:
        if self._periods is not None and period is not None and period not in self._periods:
            raise ValueError(f"a Gap falls in period {period!r}, which the window does not declare")

    def _frontier(self) -> datetime | None:
        if self._periods is None or not self._captures:
            return None
        ends = list(self._periods.values())
        position = {key: index for index, key in enumerate(self._periods)}    # one lookup per Gap
        blocked = min((0 if period is None else position[period] for period in self._blocks),
                      default=len(ends))
        if not blocked:
            return None
        return min(ends[blocked - 1], *(entry.captured_at for entry in self._captures.values()))

    # --- result ----------------------------------------------------------------------------

    def finish(self, *, extras: Mapping[str, Any] | None = None) -> AdapterRun:
        """The run, with its Adapter-run Manifest. Call it once, on early returns too.

        ``extras`` holds Source-specific facts no standard field carries. They must be plain
        JSON (str, int, finite float, bool, None, list, dict with str keys), so the Manifest the
        store keeps equals the run's; anything else fails here, before staging writes a segment.
        """
        if self._finished:
            raise RuntimeError("RunRecorder.finish() was already called")
        _require_plain_json(dict(extras or {}), "extras")
        self._finished = True
        return AdapterRun(
            self.run_id, self.source_id, self.selection, tuple(self._records.values()),
            tuple(self._gaps), adapter_version=self.adapter_version,
            raw_captures=tuple(self._captures.values()), expected_records=self.expected_records,
            duplicate_copies=self._duplicates, raw_only_rows=self._raw_only,
            complete_coverage_frontier=self._frontier(), discovery_cursor=self.discovery_cursor,
            extras=dict(extras or {}),
        )


def _period_of(time_range: tuple[str | None, str | None] | None, period: str | None) -> str | None:
    """The period a Gap or a copy falls in: named explicitly, else the start of its time range."""
    return period if period is not None else time_range[0] if time_range else None


def _require_plain_json(value: object, where: str) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{where} is not a finite number")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _require_plain_json(item, f"{where}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{where} has a key that is not a string: {key!r}")
            _require_plain_json(item, f"{where}[{key!r}]")
        return
    raise TypeError(f"{where} is {type(value).__name__}, not plain JSON")


class NativeCopies(Generic[T]):
    """The copies a run reads of items with a native identity (an article id, a revision id).

    One native identity must mean one content. An identical copy collapses into the first one
    read. Copies that disagree are all dropped, become one ``conflicting_native_identity`` Gap and
    count as raw-only rows: without a native edit order the run cannot tell which copy is current,
    and the Record store refuses one record_id with two contents anyway. The Gap carries the
    first copy's time range; in a windowed run every dropped copy holds the frontier before its
    own period, so the earliest of them decides.
    """

    def __init__(self, recorder: RunRecorder) -> None:
        self._recorder = recorder
        # identity -> (content, item, the first copy's time range, the first copy's period)
        self._kept: dict[str, tuple[object, T, tuple[str | None, str | None] | None, str | None]] = {}
        self._conflicting: set[str] = set()

    def add(self, identity: str, content: object, item: T, *,
            time_range: tuple[str | None, str | None] | None = None,
            period: str | None = None) -> None:
        """Offer one copy: ``content`` is compared for equality, ``item`` is what is kept."""
        recorder = self._recorder
        if identity in self._conflicting:
            recorder._raw_only += 1
            recorder._block(_period_of(time_range, period))
            return
        prior = self._kept.get(identity)
        if prior is None:
            self._kept[identity] = (content, item, time_range, period)
        elif prior[0] == content:
            recorder._duplicates += 1
        else:
            del self._kept[identity]
            self._conflicting.add(identity)
            recorder._raw_only += 1       # the first copy; raw_only_row counts this one
            recorder.raw_only_row(identity, CONFLICTING_NATIVE_IDENTITY,
                                  time_range=prior[2], period=prior[3])
            recorder._block(_period_of(time_range, period))

    def get(self, identity: str) -> T | None:
        """The kept copy of one identity; None when none was read or its copies disagreed."""
        kept = self._kept.get(identity)
        return None if kept is None else kept[1]

    def conflicting(self, identity: str) -> bool:
        return identity in self._conflicting

    def kept(self) -> list[T]:
        """Every kept item, in the order its identity was first read."""
        return [kept[1] for kept in self._kept.values()]
