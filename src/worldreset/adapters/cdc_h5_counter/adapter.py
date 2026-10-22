"""Verified H5 primary counts and independently dated FluView supporting reports."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

from .evidence import (
    LICENSE,
    ZONE,
    EvidenceError,
    groups,
    listing_name,
    page_name,
    parse_cdx,
    queries,
    query_url,
    replay_url,
    route,
    stamp,
    validate,
    verify_page,
)
from .parser import Page, declared_day, parse_fluview, parse_module, parse_primary_page

SOURCE_ID = 'cdc-h5-counter'
ARCHETYPE = 'numeric_releases'
ADAPTER_VERSION = 'cdc-h5-counter-v1'


def query_interval(lo, hi):
    def day(value):
        if len(value) == 14:
            return stamp(value).astimezone(ZoneInfo(ZONE)).date().isoformat()
        return f'{value[:4]}-{value[4:6]}-{value[6:8]}'
    return day(lo), day(hi)


def row_interval(row, fallback):
    try:
        day = stamp(row['timestamp']).astimezone(ZoneInfo(ZONE)).date().isoformat()
        return day, day
    except (EvidenceError, KeyError):
        return fallback


def load_http(recorder, name, url):
    artifact = recorder.load(name)
    response = recorder.load(name + '.response.json')
    if response.requested_url != url + '#response' or response.url != url + '#response':
        raise EvidenceError('response_proof_mismatch')
    metadata = json.loads(response.path.read_bytes())
    if metadata['status'] != 200:
        raise EvidenceError('archive_http_status')
    if metadata['url'] != url or artifact.requested_url != url or artifact.url != url:
        raise EvidenceError('archive_redirect_or_wrong_origin')
    return artifact


class CdcH5CounterAdapter:
    def __init__(self, raw_root: Path, selection: dict):
        self.raw_root, self.selection = Path(raw_root), dict(selection)
        self.start, self.end, self.capture_end = validate(selection)

    def run(self, *, run_id):
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root,
                               discovery_cursor=self.capture_end.isoformat())
        rows, inventory_rows, inventory_errors = [], 0, []
        rejected_rows = 0
        for origin, lo, hi, inventory in queries(self.selection):
            resume, seen = None, set()
            interval = query_interval(lo, hi)
            for number in range(1, 1001):
                name = listing_name(origin, lo, hi, number)
                try:
                    artifact = load_http(recorder, name, query_url(origin, lo, hi, resume))
                    part, following = parse_cdx(artifact.path.read_bytes(), origin, lo, hi)
                    for row in part:
                        row['cdx_locator'] = name
                        row['cdx_sha256'] = artifact.sha256
                        if '_error' in row and not inventory:
                            rejected_rows += 1
                            recorder.gap(f'{name}#row={row["_row_number"]}', row['_error'],
                                         time_range=row_interval(row, interval))
                    if inventory:
                        inventory_rows += len(part)
                    else:
                        rows.extend(row for row in part if '_error' not in row)
                    if following is None:
                        break
                    if following in seen:
                        raise EvidenceError('cdx_resume_loop')
                    seen.add(following)
                    resume = following
                except (OSError, ValueError, KeyError, TypeError) as error:
                    code = str(error) if isinstance(error, EvidenceError) else 'invalid_or_missing_cdx'
                    if inventory:
                        inventory_errors.append({'locator': name, 'reason': code})
                    else:
                        recorder.gap(name, code, time_range=interval)
                    break
            else:
                if inventory:
                    inventory_errors.append({'locator': name, 'reason': 'cdx_page_limit'})
                else:
                    recorder.gap(name, 'cdx_page_limit', time_range=interval)
        copies = recorder.native_copies()
        collapsed = 0
        witnessed_days = set()
        previous_page = {}
        for group in groups(rows):
            row = group[0]
            captured = stamp(row['timestamp'])
            capture_day = captured.astimezone(ZoneInfo(ZONE)).date()
            interval = (capture_day.isoformat(), capture_day.isoformat())
            name = page_name(row)
            try:
                if row['statuscode'] != '200':
                    raise EvidenceError('archive_http_status')
                artifact = load_http(recorder, name, replay_url(row))
                body = verify_page(artifact, row)   # evidence MUST precede the parser
                kind = route(row['original'])
                collapsed += len(group) - 1
                url = replay_url(row)
                if kind == 'page':
                    updated = declared_day(Page(body), 'cdc:last_updated', optional=True)
                    if updated is not None and updated.year >= 2025:
                        continue  # External-module parent is Raw evidence, never a count.
                    payload, updated = parse_primary_page(body)
                    if updated is None:
                        previous = previous_page.get(row['original'], self.start)
                        interval = (previous.isoformat(), capture_day.isoformat())
                        previous_page[row['original']] = capture_day
                        raise EvidenceError('ambiguous_page_availability_interval')
                    previous_page[row['original']] = capture_day
                    if updated.year != 2024:
                        raise EvidenceError('unsupported_page_era')
                    day, at = updated, end_of_day(updated, ZONE)
                    payload['updated_on'] = day.isoformat()
                    logical = f"primary:{payload['count_window']}:{payload['case_definition']}"
                    vintage = day.isoformat()
                elif kind == 'module':
                    if capture_day.year < 2025:
                        raise EvidenceError('unsupported_module_era')
                    payload = parse_module(body)
                    day, at = capture_day, captured
                    logical, vintage = 'primary:module_native_total', row['timestamp']
                else:
                    payload, day = parse_fluview(body)
                    if day.year < 2025:
                        raise EvidenceError('unsupported_fluview_era')
                    at = end_of_day(day, ZONE)
                    logical = 'support:' + row['original'].rsplit('/', 1)[-1]
                    vintage = day.isoformat()
                interval = (day.isoformat(), day.isoformat())
                if capture_day < day:
                    raise EvidenceError('capture_before_declared_day')
                if kind != 'fluview':
                    witnessed_days.update(stamp(r['timestamp']).astimezone(ZoneInfo(ZONE)).date()
                                          for r in group)
                if not self.start <= day <= self.end:
                    continue
                payload.update(evidence_role='supporting_report' if kind == 'fluview' else 'primary_count',
                               route=kind, vintage=vintage)
                payload['value'] = (payload['mention'] if kind == 'fluview' else
                                    f"{payload['cumulative_cases']} cases ({payload['count_window']}; {payload['case_definition']})")
                identity = logical + ':' + vintage
                record = Record(
                    record_id=f'{SOURCE_ID}:{identity}', source_id=SOURCE_ID,
                    archetype=ARCHETYPE, logical_key=logical,
                    vintage_key=vintage, native_order=vintage, available_at=at,
                    availability=AvailabilityEvidence(
                        'exact' if kind == 'module' else 'day',
                        'exact_payload_capture' if kind == 'module' else 'source_declared_time',
                        f'{url}; {kind} availability; CDX {row["cdx_locator"]}',
                        None if kind == 'module' else ZONE),
                    payload_kind='h5_support' if kind == 'fluview' else 'h5_counter',
                    payload={**payload, 'capture_url': url},
                    provenance={**artifact.as_provenance(), 'original_url': row['original'],
                                'archive_timestamp': row['timestamp'], 'cdx_digest': row['digest'],
                                'cdx_locator': row['cdx_locator'], 'cdx_sha256': row['cdx_sha256'],
                                'attribution': 'Source: CDC. Available free on the CDC website. '
                                               'Use does not imply CDC or U.S. Government endorsement.'},
                    license_tag=LICENSE,
                )
                copies.add(identity, content=payload, item=record, time_range=interval)
            except (OSError, ValueError, KeyError, TypeError) as error:
                code = str(error) if isinstance(error, EvidenceError) else 'invalid_or_missing_page'
                recorder.gap(name, code, time_range=interval)
        for record in copies.kept():
            recorder.record(record)
        if 'captures' in self.selection:
            recorder.gap(None, 'capture_selection_subsampled',
                         time_range=(self.start.isoformat(), self.end.isoformat()))
        else:
            # This measures archive coverage, NOT an assumed weekly publication schedule.
            left = self.start
            while left <= self.end:
                right = min(left + timedelta(days=6 - left.weekday()), self.end)
                if not any(left <= d <= right for d in witnessed_days):
                    recorder.gap(None, 'no_verified_capture_in_week',
                                 time_range=(left.isoformat(), right.isoformat()))
                left = right + timedelta(days=1)
        # A CDX census cannot prove that every CDC release was archived: never claim a frontier.
        return recorder.finish(extras={'cdx_rows': len(rows) + rejected_rows,
                                       'rejected_cdx_rows': rejected_rows, 'inventory_rows_raw_only': inventory_rows,
                                       'adjacent_digest_copies_collapsed': collapsed,
                                       'inventory_errors': inventory_errors})
