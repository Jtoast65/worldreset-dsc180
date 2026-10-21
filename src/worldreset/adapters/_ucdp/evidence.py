"""Bind an archived payload to its CDX timestamp/digest and the exact selected event rows."""
import base64
import gzip
import hashlib
import json
from datetime import UTC, datetime
from urllib.parse import urldefrag

from worldreset.adapters._ucdp.tables import read_rows


def archive_bound(recorder, item, artifact, rows):
    proof = item['archive']
    if proof.get('cut_manifest'):
        return archive_cut_bound(recorder, item, artifact, rows)
    archive = recorder.load(proof['filename'])
    index = recorder.load(proof['cdx_filename'])
    if not index.url.startswith('https://web.archive.org/cdx/search/cdx?'):
        raise ValueError('archive_index_url_invalid')
    entries = json.loads(index.path.read_bytes())
    header = entries[0]
    entries = [dict(zip(header, row, strict=True)) for row in entries[1:]]
    wire = archive.path.read_bytes()
    digest = base64.b32encode(hashlib.sha1(wire).digest()).decode().rstrip('=')
    original = urldefrag(artifact.url)[0]
    matches = [e for e in entries if e['original'] == original and e['digest'] == digest
               and e['timestamp'] == proof['timestamp'] and e['statuscode'] == '200']
    if len(matches) != 1:
        raise ValueError('archive_digest_or_origin_mismatch')
    expected = f"https://web.archive.org/web/{proof['timestamp']}id_/{original}"
    if archive.requested_url != expected:
        raise ValueError('archive_capture_url_mismatch')
    decoded = gzip.decompress(wire) if wire.startswith(b'\x1f\x8b') else wire
    if hashlib.sha256(decoded).hexdigest() != item['full_capture_sha256']:
        raise ValueError('archive_full_payload_mismatch')
    archived_rows = read_rows(artifact.path, data=decoded,
                              original_filename=item['original_filename'])
    if any(archived_rows.get(key) != row for key, row in rows.items()):
        raise ValueError('archive_sample_row_mismatch')
    bound = datetime.strptime(proof['timestamp'], '%Y%m%d%H%M%S').replace(tzinfo=UTC)
    if bound > archive.captured_at:
        raise ValueError('archive_timestamp_after_retrieval')
    return bound, f'{expected}#sha256={archive.sha256}'


def archive_cut_bound(recorder, item, artifact, rows):
    """Check a cut manifest produced only after acquisition verified the complete archive.

    Like the repository's news subsample manifest, this records the full input's hashes and
    the cut. The complete large input is not committed; row membership is verified during
    acquisition, not independently recomputed from the small manifest at every Adapter run.
    """
    proof = item['archive']
    manifest = recorder.load(proof['cut_manifest'])
    index = recorder.load(proof['cdx_filename'])
    data = json.loads(manifest.path.read_bytes())
    if data['schema'] != 'ucdp-archive-cut-v1':
        raise ValueError('archive_cut_schema_invalid')
    original = urldefrag(artifact.url)[0]
    expected = f"https://web.archive.org/web/{proof['timestamp']}id_/{original}"
    if data['archive_url'] != expected or manifest.requested_url != expected+'#cut-proof':
        raise ValueError('archive_cut_origin_mismatch')
    if data['cut_sha256'] != artifact.sha256:
        raise ValueError('archive_cut_digest_mismatch')
    if (data['full_payload_sha256'] != item['full_capture_sha256']
            or data['timestamp'] != proof['timestamp']
            or set(data['event_ids']) != {key.removeprefix('ucdp:') for key in rows}):
        raise ValueError('archive_cut_selection_mismatch')
    if not index.url.startswith('https://web.archive.org/cdx/search/cdx?'):
        raise ValueError('archive_index_url_invalid')
    entries = json.loads(index.path.read_bytes())
    entries = [dict(zip(entries[0], row, strict=True)) for row in entries[1:]]
    matches = [e for e in entries if e['original'] == original and e['statuscode'] == '200'
               and e['timestamp'] == proof['timestamp'] and e['digest'] == data['wire_sha1']]
    if len(matches) != 1:
        raise ValueError('archive_digest_or_origin_mismatch')
    bound = datetime.strptime(proof['timestamp'], '%Y%m%d%H%M%S').replace(tzinfo=UTC)
    if bound > manifest.captured_at:
        raise ValueError('archive_timestamp_after_retrieval')
    return bound, expected+'#full_sha256='+data['full_payload_sha256']
