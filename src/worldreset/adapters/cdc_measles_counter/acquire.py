"""Resumable, paced Wayback CDX discovery and exact id_ payload acquisition.

No CDX collapse/filter is requested: every original listing, including redirects, is Raw.
Pagination follows resume keys. Full selections discover all versions without a hand-made
capture list. Re-running retries missing payloads and reuses checksum-verified captures.
"""
from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

from worldreset.adapters.capture import load_capture, record_capture, write_selection

from .evidence import (
    NEW,
    OLD,
    EvidenceError,
    groups,
    listing_name,
    page_name,
    parse_cdx,
    queries,
    query_url,
    replay_url,
    validate,
    verify_page,
)

SAMPLE = {
    'start': '2017-01-01', 'end': '2026-08-31',
    'captures': [
        {'timestamp': '20170606215336', 'original': OLD},
        {'timestamp': '20180606060205', 'original': OLD},
        {'timestamp': '20190601182201', 'original': OLD},
        {'timestamp': '20190610171734', 'original': OLD},
        {'timestamp': '20200601075802', 'original': OLD},
        {'timestamp': '20240607111022', 'original': NEW},
        {'timestamp': '20250603164722', 'original': NEW},
        {'timestamp': '20260601200629', 'original': NEW},
    ],
}
RETRIES = 5
PAUSE_SECONDS = 1.0
MAX_BYTES = 32 * 1024 * 1024


def retry_wait(attempt, response=None):
    delay = min(2 ** (attempt + 1), 60)
    if response is not None:
        retry = response.headers.get('retry-after', '')
        try:
            delay = max(delay, float(retry))
        except ValueError:
            try:
                delay = max(delay, (parsedate_to_datetime(retry) - datetime.now(UTC)).total_seconds())
            except (ValueError, TypeError):
                pass
    return min(delay, 300)


class Fetcher:
    def __init__(self, root, client, sleep=time.sleep):
        self.root, self.client, self.sleep = Path(root), client, sleep

    def fetch(self, filename, url):
        if (self.root / filename).exists():
            artifact = load_capture(self.root, filename)
            if artifact.requested_url != url:
                raise EvidenceError('capture_request_mismatch')
            return artifact
        for attempt in range(RETRIES + 1):
            response = None
            try:
                response = self.client.get(url, follow_redirects=False)
                if response.status_code == 429 or response.status_code >= 500:
                    response.raise_for_status()
                # Persist terminal statuses as Raw too; the Adapter rejects their evidence.
                if len(response.content) > MAX_BYTES:
                    raise EvidenceError('capture_too_large')
                now = datetime.now(UTC)
                headers = {key: value for key, value in response.headers.items()
                           if key.lower() in ('content-type', 'location', 'memento-datetime',
                                              'x-archive-orig-last-modified', 'retry-after')}
                record_capture(self.root, filename + '.response.json', url + '#response',
                               json.dumps({'status': response.status_code, 'headers': headers,
                                           'url': str(response.url)}, sort_keys=True).encode(),
                               captured_at=now, content_type='application/json')
                return record_capture(self.root, filename, url, response.content,
                                      captured_at=now, content_type=response.headers.get('content-type'),
                                      final_url=str(response.url))
            except (httpx.TransportError, httpx.HTTPStatusError):
                if attempt == RETRIES:
                    raise
                self.sleep(retry_wait(attempt, response))
            finally:
                self.sleep(PAUSE_SECONDS)
        raise AssertionError('unreachable')


def acquire(raw_root: Path, selection: dict, *, contact_email=None, client=None,
            sleep=time.sleep) -> dict:
    validate(selection)
    root = Path(raw_root)
    write_selection(root, selection, keep_existing=True)
    if client is None:
        # A contact is sent only in the User-Agent; it is never stored in Raw or Records.
        agent = 'WorldReset-research/0.1'
        if contact_email:
            agent += f' ({contact_email})'
        with httpx.Client(timeout=60, headers={'User-Agent': agent}) as session:
            return acquire(root, selection, client=session, sleep=sleep)
    fetcher = Fetcher(root, client, sleep)
    rows, failures = [], []
    for origin, lo, hi, inventory in queries(selection):
        resume, seen = None, set()
        for number in range(1, 1001):
            name = listing_name(origin, lo, hi, number)
            url = query_url(origin, lo, hi, resume)
            try:
                artifact = fetcher.fetch(name, url)
                part, following = parse_cdx(artifact.path.read_bytes(), origin, lo, hi)
                if not inventory:
                    rows.extend(row for row in part if '_error' not in row)
                if following is None:
                    break
                if following in seen:
                    raise EvidenceError('cdx_resume_loop')
                seen.add(following)
                resume = following
            except (httpx.HTTPError, OSError, ValueError):
                failures.append(name)
                break
        else:
            failures.append(name)
    for group in groups(rows):
        row = group[0]
        if row['statuscode'] != '200' or row['mimetype'] not in ('text/html', 'application/xhtml+xml'):
            continue
        try:
            artifact = fetcher.fetch(page_name(row), replay_url(row))
            verify_page(artifact, row)
        except (httpx.HTTPError, OSError, ValueError):
            failures.append(page_name(row))
    # Operational report is not source evidence. Offline replay independently verifies all Raw.
    (root / 'acquisition-report.json').write_text(json.dumps({'failed_captures': failures}, indent=2))
    return dict(selection)
