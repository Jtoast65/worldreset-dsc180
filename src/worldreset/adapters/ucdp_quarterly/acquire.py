"""Capture native UCDP quarterly releases for an explicit selection."""
from worldreset.adapters._ucdp.acquire import acquire_selection

SAMPLE = {'start_day': '2017-01-01', 'end_day': '2026-08-31', 'releases': [{'release': '25.01.25.09', 'original_filename': 'GEDEvent_v25_01_25_09.csv', 'filename': 'verified/25.01.25.09.csv', 'complete': False, 'event_ids': ['559554'], 'archive': {'timestamp': '20251121102617', 'cut_manifest': 'verified/25.01.25.09.proof.json', 'cdx_filename': 'verified/25.01.25.09.cdx.json'}}, {'release': '25.01.25.12', 'original_filename': 'GEDEvent_v25_01_25_12.csv', 'filename': 'verified/25.01.25.12.csv', 'complete': False, 'event_ids': ['559554'], 'archive': {'timestamp': '20260218195508', 'cut_manifest': 'verified/25.01.25.12.proof.json', 'cdx_filename': 'verified/25.01.25.12.cdx.json'}}]}


def acquire(raw_root, selection, *, contact_email=None):
    """The sample selects event rows; full backfills omit event_ids and use complete=True."""
    return acquire_selection(raw_root, selection, 'quarterly')
