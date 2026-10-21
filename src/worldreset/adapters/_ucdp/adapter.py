"""Evidence-gated UCDP event Vintages, with deletions only inside comparable complete scopes."""
from __future__ import annotations

import csv
import re
import zipfile
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from worldreset.adapters._ucdp.evidence import archive_bound
from worldreset.adapters._ucdp.tables import in_window, read_rows
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Snapshot, changes, tombstone
from worldreset.core.models import AvailabilityEvidence, Record

ARCHETYPE = 'event_tables'
LICENSE_TAG = 'ucdp:CC-BY-4.0:attribution'
ADAPTER_VERSION = 'ucdp-v2-public-evidence-only'


def release_order(release: str, family: str) -> str:
    pattern = {'monthly': r'(\d{2})\.0\.(\d{1,2})',
               'quarterly': r'(\d{2})\.01\.(\d{2})\.(\d{2})',
               'annual': r'(\d{2})\.1'}[family]
    match = re.fullmatch(pattern, release)
    if not match:
        raise ValueError(f'invalid {family} release: {release}')
    parts = [int(p) for p in match.groups()]
    if family == 'quarterly' and parts[0] != parts[1]:
        raise ValueError('quarterly year mismatch')
    if family != 'annual' and not 1 <= parts[-1] <= 12:
        raise ValueError('invalid release month')
    return '.'.join(f'{p:02}' for p in parts)


def monthly_bound(release: str) -> datetime:
    yy, _, mm = map(int, release.split('.'))
    month, year = (1, 2001 + yy) if mm == 12 else (mm + 1, 2000 + yy)
    return datetime.combine(date(year, month, 20), time(23, 59, 59),
                            ZoneInfo('Europe/Stockholm')).astimezone(UTC)


class UcdpAdapter:
    """The subclass supplies source_id/family; selections name retained native captures."""
    source_id: str
    family: str

    def __init__(self, raw_root: Path, selection: dict):
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str):
        recorder = RunRecorder(self.source_id, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        entries = self.selection.get('releases', [])
        chosen = {}
        for item in entries:
            try:
                order = release_order(item['release'], self.family)
                chosen.setdefault(order, []).append(item)
            except (ValueError, KeyError, TypeError) as error:
                recorder.gap(item.get('filename'), f'invalid_or_missing_capture:{error}')
        parsed = self._captures(recorder, chosen)
        standing = {}
        selected_keys = set()
        for snapshot, item, artifact in parsed:
            scope = item['release'].split('.')[0] if self.family == 'quarterly' else 'annual'
            if self.family == 'quarterly' and scope not in standing:
                standing.clear()
            complete = bool(item.get('complete')) and self.family != 'monthly'
            before = standing.get(scope)
            if complete:
                if before and snapshot.available_at < before.available_at:
                    recorder.gap(artifact.locator, 'public_evidence_order_conflict')
                    continue
                delta = changes([before, snapshot] if before else [snapshot])
                selected = (c for c in delta if c.snapshot is snapshot)
                standing[scope] = snapshot
            else:
                selected = changes([snapshot])
                standing.pop(scope, None)
            for change in selected:
                row = change.row if change.row is not None else before.rows[change.key]
                # Retain later changes even if a corrected interval moves outside selection;
                # otherwise the previously selected event would stay visible with stale dates.
                if change.key not in selected_keys and not in_window(dict(row), self.selection):
                    continue
                selected_keys.add(change.key)
                if change.deleted:
                    recorder.record(tombstone(
                        self.source_id, ARCHETYPE, change.key, snapshot, LICENSE_TAG,
                        payload={'since': snapshot.vintage_key, 'event_id': change.key}))
                else:
                    recorder.record(Record(
                        record_id=f'{self.source_id}:{change.key}:{snapshot.vintage_key}',
                        source_id=self.source_id, archetype=ARCHETYPE, logical_key=change.key,
                        vintage_key=snapshot.vintage_key, native_order=snapshot.order,
                        available_at=snapshot.available_at, availability=snapshot.availability,
                        payload_kind='row', payload={**row, 'since': snapshot.vintage_key},
                        provenance={**artifact.as_provenance(),
                                    'release': snapshot.vintage_key,
                                    'first_print_verified': False}, license_tag=LICENSE_TAG))
        return recorder.finish(extras={'first_print_verified': False,
                                       'availability_policy': 'verified_public_archive_only'})

    def _captures(self, recorder, chosen):
        # Parse one release at a time; a full backfill must not retain nine expanded GED
        # tables alongside the emitted Records. Only the preceding comparable table is needed.
        for order, items in sorted(chosen.items()):
            if len(items) != 1:
                recorder.gap(None, 'conflicting_release_selection')
                continue
            item = items[0]
            filename = item.get('filename')
            try:
                artifact = recorder.load(filename)
                rows = read_rows(artifact.path, original_filename=item.get('original_filename',
                                                                          filename))
                # Acquisition time is provenance only. Neither a release label nor today's
                # successful download proves the historical availability of these bytes.
                if not item.get('archive'):
                    recorder.gap(filename, 'historical_availability_unrecovered',
                                 time_range=(self.selection['start_day'], self.selection['end_day']))
                    continue
                available, reference = archive_bound(recorder, item, artifact, rows)
                if self.family == 'monthly':
                    available = max(available, monthly_bound(item['release']))
                evidence = AvailabilityEvidence(
                    'exact', 'exact_payload_capture',
                    reference, 'Europe/Stockholm')
                snapshot = Snapshot(item['release'], order, available, evidence,
                                    artifact.as_provenance(), rows)
                recorder.gap(filename, 'historical_availability_unrecovered',
                             time_range=(self.selection['start_day'], self.selection['end_day']))
                if not item.get('complete', False):
                    recorder.gap(filename, 'release_subsampled')
                yield snapshot, item, artifact
            except (OSError, ValueError, KeyError, TypeError, UnicodeError, csv.Error,
                    zipfile.BadZipFile, EOFError, StopIteration, IndexError) as error:
                recorder.gap(filename, f'invalid_or_missing_capture:{error}')
