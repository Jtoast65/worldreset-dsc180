"""Strict CDX discovery and proof binding shared by acquisition and offline replay."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import UTC, date, datetime
from urllib.parse import urlencode, urlsplit

OLD = 'https://www.cdc.gov/measles/cases-outbreaks.html'
NEW = 'https://www.cdc.gov/measles/data-research/index.html'
H5_PAGE = 'https://www.cdc.gov/bird-flu/situation-summary/index.html'
H5_CSV = 'https://www.cdc.gov/bird-flu/modules/situation-summary/h5-current-data-bites-text.csv'
WEEKLY = 'https://www.cdc.gov/wcms/vizdata/measles/MeaslesCasesWeekly.json'
PAGES = (OLD, NEW)
INVENTORY = (H5_PAGE, H5_CSV, WEEKLY)
CDX = 'https://web.archive.org/cdx/search/cdx'
ZONE = 'America/New_York'
LICENSE = 'cdc-us-government:public-domain:attribution-no-endorsement'


class EvidenceError(ValueError):
    """Stable reason code, never a Python exception message in a Gap."""


def origin_key(url):
    p = urlsplit(url)
    if (p.scheme not in ('http', 'https') or p.netloc not in ('cdc.gov', 'www.cdc.gov')
            or p.query or p.fragment):
        raise EvidenceError('invalid_origin')
    return p.path


def stamp(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{14}', value):
        raise EvidenceError('invalid_timestamp')
    try:
        return datetime.strptime(value, '%Y%m%d%H%M%S').replace(tzinfo=UTC)
    except ValueError as error:
        raise EvidenceError('invalid_timestamp') from error


def validate(selection):
    start, end = date.fromisoformat(selection['start']), date.fromisoformat(selection['end'])
    capture_end = date.fromisoformat(selection.get('capture_end', selection['end']))
    if start > end or capture_end < end:
        raise ValueError('invalid_selection_window')
    urls = selection.get('urls', list(PAGES))
    inventory = selection.get('inventory_urls', [])
    if not urls or len(urls) != len(set(urls)) or any(u not in PAGES for u in urls):
        raise ValueError('invalid_measles_urls')
    if any(u not in INVENTORY for u in inventory):
        raise ValueError('invalid_inventory_urls')
    if 'captures' in selection:
        if not selection['captures']:
            raise ValueError('empty_capture_selection')
        for item in selection['captures']:
            stamp(item['timestamp'])
            if origin_key(item['original']) not in {origin_key(u) for u in urls}:
                raise ValueError('invalid_sample_origin')
    return start, end, capture_end


def queries(selection):
    """Year-bounded queries (no status/digest filter); samples request exact captures."""
    start, _, capture_end = validate(selection)
    if 'captures' in selection:
        for item in selection['captures']:
            yield item['original'], item['timestamp'], item['timestamp'], False
    else:
        for year in range(start.year, capture_end.year + 1):
            lo, hi = max(start, date(year, 1, 1)), min(capture_end, date(year, 12, 31))
            for url in selection.get('urls', PAGES):
                yield url, lo.strftime('%Y%m%d'), hi.strftime('%Y%m%d'), False
    for url in selection.get('inventory_urls', []):
        for year in range(max(start.year, 2024), capture_end.year + 1):
            lo, hi = max(start, date(year, 1, 1)), min(capture_end, date(year, 12, 31))
            yield url, lo.strftime('%Y%m%d'), hi.strftime('%Y%m%d'), True


def query_url(origin, lo, hi, resume=None):
    params = {'url': origin, 'from': lo, 'to': hi, 'output': 'json',
              'limit': '10000', 'showResumeKey': 'true'}
    if resume:
        params['resumeKey'] = resume
    return CDX + '?' + urlencode(params)


def listing_name(origin, lo, hi, page):
    key = hashlib.sha256(origin.encode()).hexdigest()[:12]
    return f'cdx/{key}-{lo}-{hi}-{page:04d}.json'


def parse_cdx(body, origin, lo, hi):
    try:
        text = body.decode('utf-8').strip()
        data, offset = json.JSONDecoder().raw_decode(text)
        resume = text[offset:].strip() or None
        if resume and ('\n' in resume or len(resume) > 4096):
            raise ValueError('invalid resume key')
        if not isinstance(data, list):
            raise TypeError('not an array')
        if not data:
            return [], resume
        columns = data[0]
        required = {'timestamp', 'original', 'mimetype', 'statuscode', 'digest'}
        if not isinstance(columns, list) or not required <= set(columns):
            raise ValueError('missing columns')
        rows = []
        for number, values in enumerate(data[1:], 1):
            row = {'_row_number': number}
            if (not isinstance(values, list) or len(values) != len(columns)
                    or not all(isinstance(value, str) for value in values)):
                row['_error'] = 'invalid_cdx_row'
            else:
                row.update(zip(columns, values))
                try:
                    stamp(row['timestamp'])
                    if not lo.ljust(14, '0') <= row['timestamp'] <= hi.ljust(14, '9'):
                        raise EvidenceError('cdx_row_outside_query')
                    if origin_key(row['original']) != origin_key(origin):
                        raise EvidenceError('cdx_origin_mismatch')
                except EvidenceError as error:
                    row['_error'] = str(error)
            rows.append(row)
        return rows, resume
    except (ValueError, TypeError, KeyError, UnicodeError) as error:
        raise EvidenceError('invalid_cdx_listing') from error


def groups(rows):
    """Collapse only adjacent equal digests within each original URL; retain A/B/A."""
    result = []
    previous = {}
    for row in sorted(rows, key=lambda r: (r['timestamp'], r['original'])):
        # Redirects and errors break a run of identical payloads.
        key = row['original']
        if (row['statuscode'] != '200' or row['mimetype'] not in ('text/html', 'application/xhtml+xml')
                or not re.fullmatch('[A-Z2-7]{32}', row['digest'])):
            previous.pop(key, None)
            result.append([row])
        elif key in previous and previous[key][0]['digest'] == row['digest']:
            previous[key].append(row)
        else:
            group = [row]
            previous[key] = group
            result.append(group)
    return sorted(result, key=lambda g: (g[0]['timestamp'], g[0]['original']))


def replay_url(row):
    return f"https://web.archive.org/web/{row['timestamp']}id_/{row['original']}"


def page_name(row):
    key = hashlib.sha256(row['original'].encode()).hexdigest()[:12]
    return f"pages/{row['timestamp']}-{key}.html"


def verify_page(artifact, row):
    if row['statuscode'] != '200':
        raise EvidenceError('archive_http_status')
    if row['mimetype'] not in ('text/html', 'application/xhtml+xml'):
        raise EvidenceError('archive_not_html')
    expected = replay_url(row)
    if artifact.requested_url != expected or artifact.url != expected:
        raise EvidenceError('archive_redirect_or_wrong_origin')
    body = artifact.path.read_bytes()
    if base64.b32encode(hashlib.sha1(body).digest()).decode() != row['digest']:
        raise EvidenceError('cdx_digest_mismatch')
    return body
