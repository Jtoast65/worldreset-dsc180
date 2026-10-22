"""H5 evidence and route separation, using only offline transports and retained Raw."""
import base64
import hashlib
import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from worldreset.adapters.cdc_h5_counter.acquire import Fetcher, acquire
from worldreset.adapters.cdc_h5_counter.adapter import CdcH5CounterAdapter
from worldreset.adapters.cdc_h5_counter.evidence import CSV, FLUVIEW, PAGE, EvidenceError, groups
from worldreset.adapters.cdc_h5_counter.parser import (
    parse_fluview,
    parse_module,
    parse_primary_page,
)


def html(day='March 11, 2024', count=4):
    meta = f'<meta property="cdc:last_updated" content="{day}">' if day else ''
    return (meta + '<h1>H5N1 Bird Flu</h1>' +
            f'<p>Total Reported Human Cases in the United States: <b>{count}</b> (since 2022)</p>').encode()


def csv(count=68):
    return f'Label,Text,Data\r\nCases in the U.S.,,{count}\r\nNational Human cases,,4\r\n'.encode()


def flu(day='January 31, 2025', updated=None):
    return (f'<meta property="cdc:first_published" content="{day}">'
            f'<meta property="cdc:last_updated" content="{updated or day}">'
            '<h3>Novel Influenza A Virus</h3><p>No confirmed human infections with influenza A(H5) virus were reported this week.</p>'
            '<h3>Laboratory</h3><p>999 specimens</p>').encode()


def row(ts, body, origin=PAGE, **overrides):
    return {'timestamp': ts, 'original': origin, 'mimetype': 'text/csv' if origin == CSV else 'text/html',
            'statuscode': '200', 'digest': base64.b32encode(hashlib.sha1(body).digest()).decode(), **overrides}


def run_fake(root, rows, bodies, selection=None):
    selection = selection or {'start': '2024-01-01', 'end': '2025-12-31'}
    calls = []
    def respond(request):
        calls.append(str(request.url))
        if '/cdx/' in request.url.path:
            q = request.url.params
            matches = [r for r in rows if (r['original'] == q['url'] or
                       q['url'].endswith('*') and r['original'].startswith(q['url'][:-1]))
                       and q['from'].ljust(14, '0') <= r['timestamp'] <= q['to'].ljust(14, '9')]
            header = ['timestamp', 'original', 'mimetype', 'statuscode', 'digest']
            return httpx.Response(200, json=[header, *[[r[k] for k in header] for r in matches]])
        ts = request.url.path.split('/')[2].removesuffix('id_')
        return httpx.Response(200, content=bodies[ts])
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        acquire(root, selection, client=client, sleep=lambda _: None)
    return CdcH5CounterAdapter(root, selection).run(run_id='test'), calls


def write_sample(raw_root):
    bodies = {'20240309120000': html('March 8, 2024'), '20240312120000': html(),
              '20250218194824': csv(), '20250131200536': flu()}
    rows = [row(ts, body, CSV if ts.startswith('202502') else
                FLUVIEW + '2025-week-04.html' if ts.startswith('202501') else PAGE)
            for ts, body in bodies.items()]
    selection = {'start': '2024-01-01', 'end': '2025-12-31'}
    run_fake(raw_root, rows, bodies, selection)
    return selection


def sample_records(tmp_path):
    return list(CdcH5CounterAdapter(tmp_path, write_sample(tmp_path)).run(run_id='sample').records)


def test_full_selection_records_exact_times_dst_and_resume(tmp_path):
    selection = write_sample(tmp_path)
    run = CdcH5CounterAdapter(tmp_path, selection).run(run_id='full')
    assert sorted(r.available_at.isoformat() for r in run.records) == [
        '2024-03-09T04:59:59.999999+00:00', '2024-03-12T03:59:59.999999+00:00',
        '2025-02-01T04:59:59.999999+00:00', '2025-02-18T19:48:24+00:00']
    assert all(g.time_range for g in run.gaps)
    assert run.complete_coverage_frontier is None
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail('rerun fetched'))) as client:
        acquire(tmp_path, selection, client=client, sleep=lambda _: None)
    assert CdcH5CounterAdapter(tmp_path, selection).run(run_id='again').records == run.records
    for r in run.records:
        assert r.availability.basis == ('exact_payload_capture' if r.payload['route'] == 'module' else 'source_declared_time')
    support = next(r for r in run.records if r.payload['route'] == 'fluview')
    assert 'cumulative_cases' not in support.payload
    assert '999' not in support.payload['mention']


def test_digest_verified_before_parsing(tmp_path, monkeypatch):
    import worldreset.adapters.cdc_h5_counter.adapter as module
    monkeypatch.setattr(module, 'parse_module', lambda _: pytest.fail('parsed unverified bytes'))
    body = csv()
    run, _ = run_fake(tmp_path, [row('20250218194824', body, CSV)], {'20250218194824': body + b'x'})
    assert not run.records
    assert 'cdx_digest_mismatch' in {g.reason for g in run.gaps}


def test_missing_page_date_is_interval_gap(tmp_path):
    a, b = html(), html(None, 5)
    run, _ = run_fake(tmp_path, [row('20240312120000', a), row('20240315120000', b)],
                      {'20240312120000': a, '20240315120000': b})
    assert len(run.records) == 1
    gap = next(g for g in run.gaps if g.reason == 'ambiguous_page_availability_interval')
    assert gap.time_range == ('2024-03-12', '2024-03-15')


def test_conflicting_page_version_is_gap(tmp_path):
    a, b = html(), html(count=5)
    run, _ = run_fake(tmp_path, [row('20240312120000', a), row('20240313120000', b)],
                      {'20240312120000': a, '20240313120000': b})
    assert not run.records
    assert 'conflicting_native_identity' in {g.reason for g in run.gaps}


@pytest.mark.parametrize('ts,accepted', [('20240311030000', False), ('20240311120000', True), ('20240321120000', True)])
def test_capture_must_support_local_declared_day(tmp_path, ts, accepted):
    body = html()
    run, _ = run_fake(tmp_path, [row(ts, body)], {ts: body})
    assert bool(run.records) == accepted


def test_2025_parent_page_does_not_supply_count(tmp_path):
    body = html('January 31, 2025', 999)
    support = flu()
    run, _ = run_fake(tmp_path, [row('20250201120000', body), row('20250131200536', support, FLUVIEW+'2025-week-04.html')],
                      {'20250201120000': body, '20250131200536': support})
    assert len(run.records) == 1
    assert run.records[0].payload['evidence_role'] == 'supporting_report'
    assert any(g.reason == 'no_verified_capture_in_week' for g in run.gaps)


def test_fluview_known_revision_not_backdated():
    with pytest.raises(EvidenceError, match='fluview_revised_since_first_publication'):
        parse_fluview(flu(updated='February 7, 2025'))


@pytest.mark.parametrize('body', [b'Label,Text,Data\nCases in the U.S.,,NA', csv()+b'Cases in the U.S.,,69\n', b'wrong,header\n'])
def test_bad_csv_fails_closed(body):
    with pytest.raises(EvidenceError):
        parse_module(body)


def test_count_windows_preserved():
    assert parse_primary_page(html())[0]['count_window'] == 'since_2022'
    assert parse_module(csv())['count_window'] == 'module_native_total'
    assert parse_module(csv())['cumulative_cases'] == 68


def test_adjacent_digests_not_global_deduplication():
    a, b = csv(68), csv(69)
    rows = [row(f'202502{d:02d}120000', body, CSV) for d, body in zip([18,19,20,21], [a,a,b,a])]
    assert [len(g) for g in groups(rows)] == [2,1,1]


def test_wrong_replay_url_in_sidecar(tmp_path):
    selection = write_sample(tmp_path)
    path = next(tmp_path.glob('pages/20240309120000-*.html.capture.json'))
    data = json.loads(path.read_text())
    original = data['url']
    data['url'] = original.replace('20240309120000', '20240310120000')
    assert data['url'] != original
    path.write_text(json.dumps(data))
    run = CdcH5CounterAdapter(tmp_path, selection).run(run_id='tampered')
    assert 'archive_redirect_or_wrong_origin' in {g.reason for g in run.gaps}


def test_pacing_retry_and_cache(tmp_path):
    statuses, waits = iter([429, 503, 200]), []
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(next(statuses), content=b'ok'))) as client:
        f = Fetcher(tmp_path, client, waits.append)
        f.fetch('test', 'https://example.org/test')
        f.fetch('test', 'https://example.org/test')
    assert waits == [2, 1.0, 4, 1.0, 1.0]


def test_real_sample():
    root = Path(__file__).resolve().parents[2] / 'samples/cdc-h5-counter'
    run = CdcH5CounterAdapter(root, json.loads((root/'selection.json').read_text())).run(run_id='real')
    assert sorted(r.payload['cumulative_cases'] for r in run.records if 'cumulative_cases' in r.payload) == [4,66,68,69]
    assert len([r for r in run.records if r.payload['route'] == 'fluview']) == 1
    assert 'cdx_digest_mismatch' in {g.reason for g in run.gaps}


def test_visibility_and_support_cannot_replace_primary(tmp_path):
    from worldreset import publication
    from worldreset.research.models import SearchRequest
    from worldreset.research.service import ResearchService
    from worldreset.storage.record_store import RecordStore
    root = tmp_path/'raw'
    run = CdcH5CounterAdapter(root, write_sample(root)).run(run_id='visibility')
    store = RecordStore(tmp_path/'store')
    publication.publish(store, [publication.Change(run, 'fresh')])
    for r in run.records:
        assert store.get(record_id=r.record_id, as_of=r.available_at-timedelta(microseconds=1)) is None
        assert store.get(record_id=r.record_id, as_of=r.available_at) == r
    service = ResearchService(store)
    latest = max(r.available_at for r in run.records)
    q = SearchRequest(context={'as_of': latest}, source='cdc-h5-counter',
                      filters={'evidence_role': 'primary_count', 'route': 'page'}, versions='all')
    assert len(service.search(q)['record_ids']) == 2
    q.versions = 'latest'
    assert len(service.search(q)['record_ids']) == 1


def test_module_revisions_keep_first_print(tmp_path):
    a,b=csv(),csv(69)
    run,_=run_fake(tmp_path,[row('20250218194824',a,CSV),row('20250221160242',b,CSV)],
                   {'20250218194824':a,'20250221160242':b})
    assert [r.payload['cumulative_cases'] for r in run.records] == [68,69]
    assert [r.available_at.isoformat() for r in run.records] == ['2025-02-18T19:48:24+00:00','2025-02-21T16:02:42+00:00']


def test_table_rejects_wrong_total():
    root = Path(__file__).resolve().parents[2]/'samples/cdc-h5-counter/pages'
    body = next(root.glob('20250101121509-*.html')).read_bytes()
    assert parse_primary_page(body)[0]['cumulative_cases'] == 66
    altered = body.replace(b'>66<',b'>67<')
    assert altered != body
    with pytest.raises(EvidenceError,match='primary_table_total_mismatch'):
        parse_primary_page(altered)


def test_cdx_rejects_row_only_and_preserves_resume_key():
    from worldreset.adapters.cdc_h5_counter.evidence import parse_cdx
    header=['timestamp','original','mimetype','statuscode','digest']
    valid=row('20240312120000',html())
    bad={**valid,'original':'https://user@cdc.gov/bird-flu/situation-summary/index.html'}
    body=json.dumps([header,*[[r[k] for k in header] for r in [valid,bad]]]).encode()+b'\n\nresume-key\n'
    rows,resume=parse_cdx(body,PAGE,'20240301','20240331')
    assert '_error' not in rows[0]
    assert rows[1]['_error']=='invalid_origin'
    assert resume=='resume-key'


def test_paginated_cdx_retained_and_duplicate_capture_collapsed(tmp_path):
    body=html()
    rows=[row('20240312120000',body),row('20240313120000',body)]
    header=['timestamp','original','mimetype','statuscode','digest']
    calls=[]
    def respond(request):
        calls.append(str(request.url))
        if '/cdx/' in request.url.path:
            index=1 if request.url.params.get('resumeKey') else 0
            data=json.dumps([header,[rows[index][k] for k in header]]).encode()
            return httpx.Response(200,content=data+(b'\n\nnext-page\n' if index==0 else b''))
        return httpx.Response(200,content=body)
    selection={'start':'2024-03-01','end':'2024-03-31'}
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        acquire(tmp_path,selection,client=client,sleep=lambda _:None)
    run=CdcH5CounterAdapter(tmp_path,selection).run(run_id='pagination')
    assert len(run.records)==1
    assert len(calls)==3
    assert 'resumeKey=next-page' in calls[1]
    assert run.manifest.extras['adjacent_digest_copies_collapsed']==1
    assert len(run.raw_captures)==6
