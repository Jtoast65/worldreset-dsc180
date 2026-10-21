"""Synthetic captures shared by the three UCDP Source tests; no network."""
import base64
import csv
import hashlib
import io
import json
from datetime import UTC, datetime

from worldreset.adapters.capture import record_capture


def add_archive(root, item, body, timestamp):
    """Synthetic public archive evidence, separate from this test's local capture time."""
    original = 'https://ucdp.uu.se/downloads/candidateged/'+item['filename']
    wire_name = 'archive/'+item['filename']
    cdx_name = wire_name+'.cdx.json'
    record_capture(root, wire_name, f'https://web.archive.org/web/{timestamp}id_/{original}',
                   body, captured_at=datetime(2026, 10, 20, tzinfo=UTC))
    digest = base64.b32encode(hashlib.sha1(body).digest()).decode().rstrip('=')
    cdx = [['original', 'timestamp', 'statuscode', 'digest'],
           [original, timestamp, '200', digest]]
    record_capture(root, cdx_name, 'https://web.archive.org/cdx/search/cdx?url='+original,
                   json.dumps(cdx).encode(), captured_at=datetime(2026, 10, 20, tzinfo=UTC))
    item.update(original_filename=item['filename'],
                full_capture_sha256=hashlib.sha256(body).hexdigest(),
                archive={'filename': wire_name, 'cdx_filename': cdx_name, 'timestamp': timestamp})
    return item


def write_sample(root, family):
    releases = {'monthly': ['25.0.1', '25.0.2'],
                'quarterly': ['25.01.25.03', '25.01.25.06'],
                'annual': ['25.1', '26.1']}[family]
    entries = []
    for index, release in enumerate(releases):
        rows = [{'id': '101', 'date_start': '2025-01-01', 'date_end': '2025-01-01',
                 'best': 2 + index, 'low': 1, 'high': 4, 'country': 'Example',
                 'country_id': 700, 'source_headline': 'Example event', 'latitude': 1,
                 'longitude': 2, 'code_status': 'Clear', 'year': 2025}]
        if index == 0:
            rows.append({**rows[0], 'id': '102'})
        out = io.StringIO(newline='')
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        filename = release + '.csv'
        record_capture(root, filename,
                       'https://ucdp.uu.se/downloads/candidateged/' + filename,
                       out.getvalue().encode(),
                       captured_at=datetime(2026, 10, 20, tzinfo=UTC))
        item = {'filename': filename, 'release': release, 'complete': True}
        entries.append(add_archive(root, item, out.getvalue().encode(), f'2026090{1+index}000000'))
    return {'start_day': '2017-01-01', 'end_day': '2026-08-31', 'releases': entries}
