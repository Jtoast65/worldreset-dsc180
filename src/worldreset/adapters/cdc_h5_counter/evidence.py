"""Strict CDX discovery and proof binding shared by acquisition and offline replay."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import UTC, date, datetime
from urllib.parse import urlencode, urlsplit

PAGE = 'https://www.cdc.gov/bird-flu/situation-summary/index.html'
CSV = 'https://www.cdc.gov/bird-flu/modules/situation-summary/h5-current-data-bites-text.csv'
FLUVIEW = 'https://www.cdc.gov/fluview/surveillance/'
PAGES = (PAGE, CSV)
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


def route(url):
    path = origin_key(url)
    if path == origin_key(PAGE):
        return 'page'
    if path == origin_key(CSV):
        return 'module'
    if re.fullmatch(r'/fluview/surveillance/20[2-9][0-9]-week-[0-9]{1,2}\.html', path):
        return 'fluview'
    raise EvidenceError('unapproved_origin')


def validate(selection):
    start, end = date.fromisoformat(selection['start']), date.fromisoformat(selection['end'])
    capture_end = date.fromisoformat(selection.get('capture_end', selection['end']))
    if start > end or capture_end < end:
        raise ValueError('invalid_selection_window')
    if 'captures' in selection:
        if not selection['captures']:
            raise ValueError('empty_capture_selection')
        for item in selection['captures']:
            stamp(item['timestamp'])
            route(item['original'])
    return start, end, capture_end


def queries(selection):
    start, _, capture_end = validate(selection)
    if 'captures' in selection:
        for item in selection['captures']:
            yield item['original'], item['timestamp'], item['timestamp'], False
    else:
        for year in range(max(2024, start.year), capture_end.year + 1):
            lo, hi = max(start, date(year, 1, 1)), min(capture_end, date(year, 12, 31))
            origins = [PAGE]
            if year >= 2025:
                origins += [CSV, FLUVIEW + str(year) + '-week-*']
            for url in origins:
                yield url, lo.strftime('%Y%m%d'), hi.strftime('%Y%m%d'), False


def matches_origin(actual, expected):
    route(actual)
    if expected.endswith('*'):
        return origin_key(actual).startswith(origin_key(expected)[:-1])
    return origin_key(actual) == origin_key(expected)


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
                    if not matches_origin(row['original'], origin):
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
        if (row['statuscode'] != '200' or row['mimetype'] not in ('text/html', 'application/xhtml+xml', 'text/csv', 'application/octet-stream', 'text/plain')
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
    suffix = 'csv' if route(row['original']) == 'module' else 'html'
    return f"pages/{row['timestamp']}-{key}.{suffix}"


def verify_page(artifact, row):
    if row['statuscode'] != '200':
        raise EvidenceError('archive_http_status')
    if row['mimetype'] not in ('text/html', 'application/xhtml+xml', 'text/csv', 'application/octet-stream', 'text/plain'):
        raise EvidenceError('archive_unsupported_content_type')
    expected = replay_url(row)
    if artifact.requested_url != expected or artifact.url != expected:
        raise EvidenceError('archive_redirect_or_wrong_origin')
    body = artifact.path.read_bytes()
    if base64.b32encode(hashlib.sha1(body).digest()).decode() != row['digest']:
        raise EvidenceError('cdx_digest_mismatch')
    return body
