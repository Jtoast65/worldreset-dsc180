"""Real UCDP archived evidence, historical search and recovered Vintage separation."""
import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.registry import run_adapter
from worldreset.publication import Change, publish
from worldreset.research.models import SearchRequest
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore

REPO = Path(__file__).resolve().parents[2]


def test_archive_bound_matches_cdx_digest_full_payload_and_selected_row(tmp_path):
    run = run_adapter('ucdp-monthly', REPO/'samples/ucdp-monthly', run_id='archive')
    first = next(r for r in run.records if r.vintage_key == '25.0.1')
    last = next(r for r in run.records if r.vintage_key == '25.0.2')
    assert first.available_at == datetime(2025, 4, 18, 6, 23, 15, tzinfo=UTC)
    assert '20250418062315id_' in first.availability.reference
    assert not first.provenance['first_print_verified']
    store = RecordStore(tmp_path/'store')
    publish(store, [Change(run, 'fresh')])
    service = ResearchService(store)

    def search(when, versions='latest'):
        return service.search(SearchRequest(context={'as_of': when}, source='ucdp-monthly',
                                             filters={'event_id': 'ucdp:562156'},
                                             versions=versions))

    assert search(last.available_at-timedelta(microseconds=1))['total'] == 0
    assert search(last.available_at)['record_ids'] == [last.record_id]
    assert set(search(first.available_at, 'all')['record_ids']) == {r.record_id for r in run.records}
    # The newer provider release was archived before the older release. Its native order
    # wins even after the older release becomes visible; neither date is a download time.
    assert search(first.available_at)['record_ids'] == [last.record_id]
    assert search(datetime(2025, 4, 19, tzinfo=UTC))['record_ids'] == [last.record_id]
    assert store.get(record_id=first.record_id, as_of=first.available_at) is not None


def test_archive_digest_mismatch_cannot_backdate_a_record(tmp_path):
    root = tmp_path/'captures'
    shutil.copytree(REPO/'samples/ucdp-monthly', root)
    selection = json.loads((root/'selection.json').read_text())
    proof = selection['releases'][0]['archive']
    index = json.loads((root/proof['cdx_filename']).read_text())
    index[1][index[0].index('digest')] = 'INVALID'
    prior = json.loads((root/(proof['cdx_filename']+'.capture.json')).read_text())
    record_capture(root, 'wrong-cdx.json', prior['url'], json.dumps(index).encode(),
                   captured_at=datetime.now(UTC))
    proof['cdx_filename'] = 'wrong-cdx.json'
    from worldreset.adapters.ucdp_monthly.adapter import UcdpMonthlyAdapter
    run = UcdpMonthlyAdapter(root, selection).run(run_id='wrong-archive')
    assert len(run.records) == 1
    assert run.records[0].vintage_key == '25.0.2'
    assert any('archive_digest_or_origin_mismatch' in gap.reason for gap in run.gaps)


def test_real_annual_values_remain_separate_vintages(tmp_path):
    run = run_adapter('ucdp-annual', REPO/'samples/ucdp-annual', run_id='annual-values')
    store = RecordStore(tmp_path/'store')
    publish(store, [Change(run, 'fresh')])
    service = ResearchService(store)
    early, late = sorted(run.records, key=lambda r:r.available_at)
    assert (early.payload['best'], late.payload['best']) == (3, 27)
    for record in [early, late]:
        response = service.search(SearchRequest(context={'as_of': record.available_at},
                                                 source='ucdp-annual'))
        assert response['record_ids'] == [record.record_id]
        assert store.get(record_id=record.record_id, as_of=record.available_at).payload['best'] \
            == record.payload['best']


@pytest.mark.parametrize(('field', 'wrong', 'reason'), [
    ('cut_sha256', '0'*64, 'archive_cut_digest_mismatch'),
    ('wire_sha1', 'INVALID', 'archive_digest_or_origin_mismatch'),
    ('full_payload_sha256', '0'*64, 'archive_cut_selection_mismatch'),
])
def test_archived_cut_manifest_must_bind_sample_and_public_evidence(tmp_path, field, wrong, reason):
    root = tmp_path/'captures'
    shutil.copytree(REPO/'samples/ucdp-monthly', root)
    selection = json.loads((root/'selection.json').read_text())
    proof = selection['releases'][1]['archive']
    filename = proof['cut_manifest']
    data = json.loads((root/filename).read_text())
    data[field] = wrong
    prior = json.loads((root/(filename+'.capture.json')).read_text())
    record_capture(root, 'wrong-proof.json', prior['url'], json.dumps(data).encode(),
                   captured_at=datetime.now(UTC))
    proof['cut_manifest'] = 'wrong-proof.json'
    from worldreset.adapters.ucdp_monthly.adapter import UcdpMonthlyAdapter
    run = UcdpMonthlyAdapter(root, selection).run(run_id='wrong-cut')
    assert [r.vintage_key for r in run.records] == ['25.0.1']
    assert any(reason in gap.reason for gap in run.gaps)
