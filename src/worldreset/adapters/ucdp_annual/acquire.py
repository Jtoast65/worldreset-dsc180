"""Capture native UCDP annual releases for an explicit selection."""
from worldreset.adapters._ucdp.acquire import acquire_selection

SAMPLE = {'start_day': '2017-01-01', 'end_day': '2026-08-31', 'releases': [{'release': '18.1', 'original_filename': 'ged181-csv.zip', 'filename': 'verified/18.1.csv', 'complete': False, 'event_ids': ['237006'], 'archive': {'timestamp': '20210422065027', 'cut_manifest': 'verified/18.1.proof.json', 'cdx_filename': 'verified/18.1.cdx.json'}}, {'release': '26.1', 'original_filename': 'ged261-csv.zip', 'filename': 'verified/26.1.csv', 'complete': False, 'event_ids': ['237006'], 'archive': {'timestamp': '20260618164146', 'cut_manifest': 'verified/26.1.proof.json', 'cdx_filename': 'verified/26.1.cdx.json'}}]}


def acquire(raw_root, selection, *, contact_email=None):
    """The sample selects event rows; full backfills omit event_ids and use complete=True."""
    return acquire_selection(raw_root, selection, 'annual')
