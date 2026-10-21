"""Capture native UCDP monthly releases for an explicit selection."""
from worldreset.adapters._ucdp.acquire import acquire_selection

SAMPLE = {'start_day': '2017-01-01', 'end_day': '2026-08-31', 'releases': [{'filename': '25.0.1.csv', 'original_filename': 'GEDEvent_v25_0_1.csv', 'release': '25.0.1', 'event_ids': ['562156'], 'complete': False, 'archive': {'filename': 'archive/25.0.1.csv.gz', 'cdx_filename': 'archive/cdx.json', 'timestamp': '20250418062315'}}, {'release': '25.0.2', 'original_filename': 'GEDEvent_v25_0_2.csv', 'filename': 'verified/25.0.2.csv', 'complete': False, 'event_ids': ['562156'], 'archive': {'timestamp': '20250418050254', 'cut_manifest': 'verified/25.0.2.proof.json', 'cdx_filename': 'verified/25.0.2.cdx.json'}}]}


def acquire(raw_root, selection, *, contact_email=None):
    """The sample selects event rows; full backfills omit event_ids and use complete=True."""
    return acquire_selection(raw_root, selection, 'monthly')
