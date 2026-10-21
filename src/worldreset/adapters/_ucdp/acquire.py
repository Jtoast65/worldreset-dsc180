"""Bounded native downloads and explicitly identified small event-row samples."""
from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import io
import json
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from worldreset.adapters.capture import capture_url, record_capture, write_selection


def write_archived_cut(root, item, original, wire, index):
    """Verify the whole archived payload against CDX, then retain its exact selected rows.

    Full archive bytes are acquisition inputs (data/ or temporary storage), not Git samples.
    The small manifest records their hashes and the cut, as for the news sample manifest.
    """
    import zipfile

    from worldreset.adapters._ucdp.tables import CANONICAL

    proof = item['archive']
    entries = json.loads(index.path.read_bytes())
    entries = [dict(zip(entries[0], row, strict=True)) for row in entries[1:]]
    wire_sha1 = base64.b32encode(hashlib.sha1(wire).digest()).decode().rstrip('=')
    if not any(e['original'] == original and e['timestamp'] == proof['timestamp']
               and e['statuscode'] == '200' and e['digest'] == wire_sha1 for e in entries):
        raise ValueError('archive_digest_or_origin_mismatch')
    payload = gzip.decompress(wire) if wire.startswith(b'\x1f\x8b') else wire
    item['full_capture_sha256'] = hashlib.sha256(payload).hexdigest()
    data = payload
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            member, = [n for n in archive.namelist() if n.endswith('.csv')
                       and '__MACOSX' not in n.split('/') and not Path(n).name.startswith('._')]
            data = archive.read(member)
    stream = io.StringIO(data.decode('utf-8-sig'), newline='')
    header = next(csv.reader(stream))
    stream.seek(0)
    if header[0].isdigit() and item['original_filename'] != 'GEDEvent_v24_0_1.csv':
        raise ValueError('unknown_headerless_schema')
    rows = (csv.DictReader(stream, fieldnames=CANONICAL) if header[0].isdigit()
            else csv.DictReader(stream))
    ids = item['event_ids']
    kept = [r for r in rows if r.get('id') in ids]
    if {r['id'] for r in kept} != set(ids) or len(kept) != len(set(ids)):
        raise ValueError('missing_or_duplicate_sample_event')
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=list(kept[0]))
    writer.writeheader()
    writer.writerows(kept)
    cut = record_capture(root, item['filename'], original+'#event_ids='+','.join(ids),
                         output.getvalue().encode(), captured_at=datetime.now(UTC),
                         content_type='text/csv')
    archive_url = f"https://web.archive.org/web/{proof['timestamp']}id_/{original}"
    manifest = {'schema': 'ucdp-archive-cut-v1', 'archive_url': archive_url,
                'timestamp': proof['timestamp'], 'wire_sha1': wire_sha1,
                'wire_sha256': hashlib.sha256(wire).hexdigest(),
                'full_payload_sha256': item['full_capture_sha256'],
                'cut_sha256': cut.sha256, 'event_ids': sorted(ids)}
    record_capture(root, proof['cut_manifest'], archive_url+'#cut-proof',
                   (json.dumps(manifest, sort_keys=True)+'\n').encode(),
                   captured_at=datetime.now(UTC), content_type='application/json')
    item['complete'] = False
    return item


def acquire_archived_cut(root, item, original):
    proof = item['archive']
    timestamp = proof['timestamp']
    datetime.strptime(timestamp, '%Y%m%d%H%M%S').replace(tzinfo=UTC)
    cdx = ('https://web.archive.org/cdx/search/cdx?url='+original.removeprefix('https://')
           +'&output=json&filter=statuscode:200&collapse=digest')
    index = capture_url(root, proof['cdx_filename'], cdx)
    archive_url = f'https://web.archive.org/web/{timestamp}id_/{original}'
    with urlopen(Request(archive_url, headers={'User-Agent': 'WorldReset-research/0.1'}),
                 timeout=60) as response:
        wire = response.read(128 * 1024 * 1024 + 1)
        if len(wire) > 128 * 1024 * 1024:
            raise ValueError('archive_payload_too_large')
    return write_archived_cut(root, item, original, wire, index)


def capture_archive(root, item, original):
    proof = item['archive']
    timestamp = proof['timestamp']
    datetime.strptime(timestamp, '%Y%m%d%H%M%S').replace(tzinfo=UTC)
    archive_url = f'https://web.archive.org/web/{timestamp}id_/{original}'
    # Keep wire bytes: CDX hashes the original compressed payload, not its HTTP decoding.
    path = Path(root)/proof['filename']
    if not path.exists():
        with urlopen(Request(archive_url, headers={'User-Agent': 'WorldReset-research/0.1'}),
                     timeout=45) as response:
            body = response.read(32 * 1024 * 1024 + 1)
            if len(body) > 32 * 1024 * 1024:
                raise ValueError('archive_evidence_too_large')
        record_capture(root, proof['filename'], archive_url, body,
                       captured_at=datetime.now(UTC))
    cdx = ('https://web.archive.org/cdx/search/cdx?url='
           + original.removeprefix('https://')
           + '&output=json&filter=statuscode:200&collapse=digest')
    capture_url(root, proof['cdx_filename'], cdx)


def acquire_selection(raw_root: Path, selection: Mapping, family: str) -> dict:
    import zipfile

    from worldreset.adapters._ucdp.adapter import release_order
    from worldreset.adapters._ucdp.tables import CANONICAL

    result = dict(selection)
    result['releases'] = []
    for item in selection['releases']:
        item = dict(item)
        release_order(item['release'], family)
        name = item['original_filename']
        directory = 'ged' if family == 'annual' else 'candidateged'
        url = f'https://ucdp.uu.se/downloads/{directory}/{name}'
        # Restrict discovery to the row's provider and avoid paths supplied as filenames.
        if Path(name).name != name or urlparse(url).hostname != 'ucdp.uu.se':
            raise ValueError('invalid UCDP filename')
        if item.get('archive', {}).get('cut_manifest'):
            result['releases'].append(acquire_archived_cut(raw_root, item, url))
            continue
        ids = item.get('event_ids')
        if not ids:
            capture_url(raw_root, item['filename'], url, max_bytes=128 * 1024 * 1024)
        else:
            with tempfile.TemporaryDirectory() as temporary:
                full = capture_url(Path(temporary), name, url, max_bytes=128 * 1024 * 1024)
                data = full.path.read_bytes()
                if zipfile.is_zipfile(io.BytesIO(data)):
                    with zipfile.ZipFile(io.BytesIO(data)) as archive:
                        member, = [n for n in archive.namelist() if n.endswith('.csv')
                                   and '__MACOSX' not in n.split('/')]
                        data = archive.read(member)
                stream = io.StringIO(data.decode('utf-8-sig'), newline='')
                header = next(csv.reader(stream))
                stream.seek(0)
                rows = (csv.DictReader(stream, fieldnames=CANONICAL) if header[0].isdigit()
                        else csv.DictReader(stream))
                kept = [r for r in rows if r.get('id') in ids]
                if {r['id'] for r in kept} != set(ids):
                    raise ValueError(f'sample event not found in {name}')
                out = io.StringIO(newline='')
                writer = csv.DictWriter(out, fieldnames=list(kept[0]))
                writer.writeheader()
                writer.writerows(kept)
                record_capture(raw_root, item['filename'],
                               url + '#event_ids=' + ','.join(ids), out.getvalue().encode(),
                               captured_at=datetime.now(UTC), content_type='text/csv')
                item['full_capture_sha256'] = full.sha256
                item['complete'] = False
        if item.get('archive'):
            capture_archive(raw_root, item, url)
        result['releases'].append(item)
    write_selection(raw_root, result)
    return result
