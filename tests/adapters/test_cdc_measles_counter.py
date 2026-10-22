"""Measles rules: evidence is checked before parsing; no network in tests."""
import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from worldreset.adapters.cdc_measles_counter.acquire import Fetcher, acquire, retry_wait
from worldreset.adapters.cdc_measles_counter.adapter import CdcMeaslesCounterAdapter
from worldreset.adapters.cdc_measles_counter.evidence import (
    NEW,
    OLD,
    EvidenceError,
    groups,
    parse_cdx,
)
from worldreset.adapters.cdc_measles_counter.parser import parse_page


def write_sample(raw_root: Path) -> dict:
    import base64
    import hashlib
    import json

    import httpx

    from worldreset.adapters.cdc_measles_counter.acquire import acquire
    from worldreset.adapters.cdc_measles_counter.evidence import OLD

    pages = {
        '20190309120000': b'<html><meta property="cdc:last_updated" content="March 8, 2019"><h1>Measles Cases and Outbreaks</h1><p>From January 1 to March 7, 2019, 228 individual cases of measles have been confirmed in 12 states.</p></html>',
        '20190312120000': b'<html><meta property="cdc:last_updated" content="March 11, 2019"><h1>Measles Cases and Outbreaks</h1><p>From January 1 to March 7, 2019, 229 individual cases of measles have been confirmed in 12 states.</p></html>',
    }
    selection = {'start': '2019-03-08', 'end': '2019-03-12', 'urls': [OLD]}
    def respond(request):
        if '/cdx/' in request.url.path:
            rows = [['timestamp', 'original', 'mimetype', 'statuscode', 'digest']]
            rows += [[ts, OLD, 'text/html', '200', base64.b32encode(hashlib.sha1(body).digest()).decode()] for ts, body in pages.items()]
            return httpx.Response(200, content=json.dumps(rows).encode())
        ts = request.url.path.split('/')[2].removesuffix('id_')
        return httpx.Response(200, content=pages[ts], headers={'content-type': 'text/html'})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        acquire(raw_root, selection, client=client, sleep=lambda _: None)
    return selection


def sample_records(tmp_path: Path):
    return list(CdcMeaslesCounterAdapter(tmp_path, write_sample(tmp_path)).run(run_id='sample').records)


def test_update_day_and_dst(tmp_path):
    records = sample_records(tmp_path)
    assert [r.available_at for r in records] == [
        datetime(2019, 3, 9, 4, 59, 59, 999999, UTC),
        datetime(2019, 3, 12, 3, 59, 59, 999999, UTC),
    ]
    assert [r.payload['cumulative_cases'] for r in records] == [228, 229]
    assert all(r.availability.precision == 'day' for r in records)
    assert all(r.availability.basis == 'source_declared_time' for r in records)



def html(update='March 11, 2019', count='229', cutoff='March 7, 2019'):
    return (f'<html><meta property="cdc:last_updated" content="{update}">'
            '<h1>Measles Cases and Outbreaks</h1>'
            f'<p>From January 1 to {cutoff}, {count} individual cases of measles '
            'have been confirmed in 12 states.</p></html>').encode()


def row(ts, body, **overrides):
    return {'timestamp': ts, 'original': OLD, 'mimetype': 'text/html', 'statuscode': '200',
            'digest': base64.b32encode(hashlib.sha1(body).digest()).decode(), **overrides}


def cdx(rows):
    header = ['timestamp', 'original', 'mimetype', 'statuscode', 'digest']
    return json.dumps([header, *[[r[k] for k in header] for r in rows]]).encode()


def run_fake(tmp_path, rows, bodies, selection=None, status=200):
    selection = selection or {'start': '2019-03-01', 'end': '2019-03-31', 'urls': [OLD]}
    calls = []
    def respond(request):
        calls.append(str(request.url))
        if '/cdx/' in request.url.path:
            return httpx.Response(200, content=cdx(rows))
        ts = request.url.path.split('/')[2].removesuffix('id_')
        return httpx.Response(status, content=bodies[ts], headers={'content-type': 'text/html'})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        acquire(tmp_path, selection, client=client, sleep=lambda _: None)
    return CdcMeaslesCounterAdapter(tmp_path, selection).run(run_id='test'), calls


def test_full_shaped_discovery_to_records_and_resume(tmp_path):
    body = html()
    r = row('20190312120000', body)
    selection = {'start': '2019-03-01', 'end': '2019-03-31', 'urls': [OLD]}
    run, calls = run_fake(tmp_path, [r], {r['timestamp']: body}, selection)
    assert len(run.records) == 1
    assert run.records[0].available_at.isoformat() == '2019-03-12T03:59:59.999999+00:00'
    assert all(g.time_range for g in run.gaps)
    assert run.complete_coverage_frontier is None
    assert len(calls) == 2
    assert 'collapse' not in calls[0] and 'filter=' not in calls[0]
    again, calls = run_fake(tmp_path, [r], {r['timestamp']: body}, selection)
    assert not calls
    assert again.records == run.records
    assert len(run.raw_captures) == 4


def test_digest_checked_before_parser(tmp_path, monkeypatch):
    import worldreset.adapters.cdc_measles_counter.adapter as module
    monkeypatch.setattr(module, 'parse_page', lambda _: pytest.fail('parsed unverified bytes'))
    body = html()
    r = row('20190312120000', body)
    run, _ = run_fake(tmp_path, [r], {r['timestamp']: body + b'changed'})
    assert not run.records
    assert 'cdx_digest_mismatch' in {g.reason for g in run.gaps}


@pytest.mark.parametrize('timestamp,accepted', [
    ('20190311030000', False),  # March 10 in New York, despite UTC date March 11
    ('20190311120000', True),   # same update day, still opens only at day-end
    ('20190321120000', True),   # late archive does not delay the documented update day
])
def test_capture_support_is_local_day_not_cutoff(tmp_path, timestamp, accepted):
    body = html()
    run, _ = run_fake(tmp_path, [row(timestamp, body)], {timestamp: body})
    assert bool(run.records) == accepted
    if accepted:
        assert run.records[0].available_at.isoformat() == '2019-03-12T03:59:59.999999+00:00'
    else:
        assert 'capture_before_update_day' in {g.reason for g in run.gaps}


def test_same_update_conflicting_count_fails_closed(tmp_path):
    first, rewrite = html(count='228'), html(count='229')
    rows = [row('20190312120000', first), row('20190313120000', rewrite)]
    run, _ = run_fake(tmp_path, rows, {r['timestamp']: b for r, b in zip(rows, [first, rewrite])})
    assert not run.records
    gap = next(g for g in run.gaps if g.reason == 'conflicting_native_identity')
    assert gap.time_range == ('2019-03-11', '2019-03-11')


def test_adjacent_digest_only_and_cdx_retained(tmp_path):
    a, b = html(), html(update='March 12, 2019')
    rows = [row('20190312120000', a), row('20190312130000', a),
            row('20190313120000', b), row('20190314120000', a)]
    assert [len(g) for g in groups(rows)] == [2, 1, 1]
    run, calls = run_fake(tmp_path, rows, dict(zip([r['timestamp'] for r in rows], [a, a, b, a])))
    assert len(calls) == 4   # CDX plus A/B/A; no global digest collapse
    assert len(run.records) == 2
    assert run.manifest.extras['adjacent_digest_copies_collapsed'] == 1
    artifact = next(c for c in run.raw_captures if c.locator.startswith('cdx/') and not c.locator.endswith('response.json'))
    assert (tmp_path / artifact.locator).read_bytes() == cdx(rows)


@pytest.mark.parametrize('status', [301, 302, 404])
def test_replay_terminal_http_status_is_raw_gap(tmp_path, status):
    body = html()
    r = row('20190312120000', body)
    run, _ = run_fake(tmp_path, [r], {r['timestamp']: body}, status=status)
    assert not run.records
    assert 'archive_http_status' in {g.reason for g in run.gaps}
    assert len(run.raw_captures) == 4


def test_cdx_wrong_origin_or_time_rejected():
    body = html()
    for r in [row('20190312120000', body, original=NEW), row('20190401120000', body)]:
        parsed, _ = parse_cdx(cdx([r]), OLD, '20190301', '20190331')
        assert parsed[0]['_error'] in {'cdx_origin_mismatch', 'cdx_row_outside_query'}


def test_cdx_pagination_and_raw_continuation(tmp_path):
    body = html()
    r = row('20190312120000', body)
    calls = []
    def respond(request):
        calls.append(str(request.url))
        if '/cdx/' in request.url.path:
            if request.url.params.get('resumeKey'):
                return httpx.Response(200, content=cdx([r]))
            return httpx.Response(200, content=cdx([]) + b'\n\nnext-key\n')
        return httpx.Response(200, content=body)
    selection = {'start': '2019-03-01', 'end': '2019-03-31', 'urls': [OLD]}
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        acquire(tmp_path, selection, client=client, sleep=lambda _: None)
    run = CdcMeaslesCounterAdapter(tmp_path, selection).run(run_id='pagination')
    assert len(run.records) == 1
    assert 'resumeKey=next-key' in calls[1]
    assert len(run.raw_captures) == 6


def test_retry_429_5xx_and_pacing(tmp_path):
    statuses = iter([429, 503, 200])
    waits = []
    def respond(request):
        return httpx.Response(next(statuses), content=b'ok', headers={'Retry-After': '3'})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        artifact = Fetcher(tmp_path, client, sleep=waits.append).fetch('test', 'https://web.archive.org/test')
    assert artifact.path.read_bytes() == b'ok'
    assert waits == [3, 1.0, 4, 1.0, 1.0]
    assert retry_wait(9) == 60


@pytest.mark.parametrize('body,expected', [
    (b'<html><h1>Measles Cases</h1><p>Page last updated: June 2, 2017</p><table><tr><th>Year</th><th>Cases</th></tr><tr><td>2016*</td><td>70</td></tr><tr><td>2017**</td><td>100</td></tr></table><p>*Cases as of December 31, 2016. **Cases as of May 20, 2017.</p></html>', (2017, 100, '2017-05-20', '2017-06-02')),
    (html(count='1,001'), (2019, 1001, '2019-03-07', '2019-03-11')),
    (b'<h1>Measles Cases</h1><meta property="cdc:last_updated" content="May 7, 2020"><p>As of May 7, 2020, there have been 12 confirmed cases in 7 jurisdictions.*</p>', (2020, 12, '2020-05-07', '2020-05-07')),
    (b'<h1>Measles Cases</h1><p>Updated on May 31, 2024.</p><p>As of May 30, 2024, a total of 146 measles cases were reported by 21 jurisdictions.</p>', (2024, 146, '2024-05-30', '2024-05-31')),
    (b'<h1>Measles Cases</h1><p>Updated on May 30, 2025.</p><p>As of May 29, 2025, a total of 1,088 confirmed<sup>*</sup> measles cases were reported by 33 jurisdictions.</p>', (2025, 1088, '2025-05-29', '2025-05-30')),
    (b'<h1>Measles Cases</h1><p>Updated on May 29, 2026.</p><p>As of May 28, 2026, 1,983 confirmed* measles cases were reported in the United States in 2026. Among these, 1,974 measles cases were reported by 40 jurisdictions.</p>', (2026, 1983, '2026-05-28', '2026-05-29')),
])
def test_four_extractors(body, expected):
    result = parse_page(body)
    assert (result.reporting_year, result.cumulative_cases, result.as_of.isoformat(), result.updated_on.isoformat()) == expected


@pytest.mark.parametrize('body,code', [
    (html().replace(b'cdc:last_updated', b'og:updated_time'), 'missing_or_conflicting_update_day'),
    (html().replace(b'cdc:last_updated', b'cdc:last_reviewed'), 'missing_or_conflicting_update_day'),
    (html() + b'<p>Updated on March 12, 2019.</p>', 'missing_or_conflicting_update_day'),
    (html(cutoff='March 12, 2019'), 'cutoff_after_update'),
    (html() + b'<p>Page not found</p>', 'soft_404'),
    (html() + b'<meta http-equiv="refresh" content="0;url=/">', 'soft_redirect'),
    (html(count='229.5'), 'unparsed_2019_narrative'),
    (html(count='-229'), 'unparsed_2019_narrative'),
    (html().replace(b'<p>', b'<script>').replace(b'</p>', b'</script>'), 'unparsed_2019_narrative'),
])
def test_fail_closed_parser(body, code):
    with pytest.raises(EvidenceError, match=code):
        parse_page(body)


def test_missing_page_and_empty_week_gap_ranges(tmp_path):
    selection = write_sample(tmp_path)
    for path in tmp_path.glob('pages/*.html'):
        path.unlink()
    run = CdcMeaslesCounterAdapter(tmp_path, selection).run(run_id='missing')
    assert not run.records
    assert all(g.time_range for g in run.gaps)
    weeks = [g.time_range for g in run.gaps if g.reason == 'no_verified_capture_in_week']
    assert weeks == [('2019-03-08', '2019-03-10'), ('2019-03-11', '2019-03-12')]


def test_record_invisible_one_microsecond_before_and_vintages(tmp_path):
    from worldreset import publication
    from worldreset.research.models import SearchRequest
    from worldreset.research.service import ResearchService
    from worldreset.storage.record_store import RecordStore
    root = tmp_path / 'raw'
    run = CdcMeaslesCounterAdapter(root, write_sample(root)).run(run_id='visibility')
    store = RecordStore(tmp_path / 'store')
    publication.publish(store, [publication.Change(run, 'fresh')])
    first, later = run.records
    for r in run.records:
        assert store.get(record_id=r.record_id, as_of=r.available_at - timedelta(microseconds=1)) is None
        assert store.get(record_id=r.record_id, as_of=r.available_at) == r
    service = ResearchService(store)
    request = SearchRequest(context={'as_of': later.available_at}, source='cdc-measles-counter', filters={'reporting_year': 2019}, versions='all')
    result = service.search(request)
    assert set(result['record_ids']) == {first.record_id, later.record_id}
    request.versions = 'latest'
    assert service.search(request)['record_ids'] == [later.record_id]
    assert store.get(record_id=first.record_id, as_of=later.available_at).payload['cumulative_cases'] == 228


def test_shipped_real_pages_pin_values_and_mismatch():
    root = Path(__file__).resolve().parents[2] / 'samples/cdc-measles-counter'
    selection = json.loads((root / 'selection.json').read_text())
    run = CdcMeaslesCounterAdapter(root, selection).run(run_id='real')
    assert [(r.payload['reporting_year'], r.payload['cumulative_cases'], r.payload['updated_on'])
            for r in run.records] == [
        (2017, 100, '2017-06-02'), (2018, 63, '2018-05-03'),
        (2019, 940, '2019-05-27'), (2019, 1022, '2019-06-10'),
        (2020, 12, '2020-05-07'), (2024, 146, '2024-05-31'), (2025, 1088, '2025-05-30'),
    ]
    assert {g.reason for g in run.gaps} == {'cdx_digest_mismatch', 'capture_selection_subsampled'}
    assert not any(r.payload['reporting_year'] == 2026 for r in run.records)


@pytest.mark.parametrize('timestamp', ['20190309120000', '20190312120000'])
def test_changed_sidecar_origin_cannot_rebind_bytes(tmp_path, timestamp):
    selection = write_sample(tmp_path)
    # Directory iteration order differs across filesystems; name the proof to corrupt.
    path, = tmp_path.glob(f'pages/{timestamp}-*.html.capture.json')
    data = json.loads(path.read_text())
    original_url = data['url']
    data['url'] = original_url.replace(f'/web/{timestamp}id_/', '/web/20190313120000id_/')
    assert data['url'] != original_url
    path.write_text(json.dumps(data))
    run = CdcMeaslesCounterAdapter(tmp_path, selection).run(run_id='wrong-replay')
    assert 'archive_redirect_or_wrong_origin' in {g.reason for g in run.gaps}
    assert len(run.records) == 1


def test_full_selection_inventory_does_not_emit_records(tmp_path):
    from worldreset.adapters.cdc_measles_counter.evidence import H5_CSV, H5_PAGE, WEEKLY
    selection = {'start': '2025-01-01', 'end': '2025-01-07', 'urls': [OLD],
                 'inventory_urls': [H5_PAGE, H5_CSV, WEEKLY]}
    body = html()
    def respond(request):
        origin = request.url.params['url']
        data = [] if origin == OLD else [row('20250103120000', body, original=origin)]
        return httpx.Response(200, content=cdx(data))
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        acquire(tmp_path, selection, client=client, sleep=lambda _: None)
    run = CdcMeaslesCounterAdapter(tmp_path, selection).run(run_id='raw-only-inventory')
    assert not run.records
    assert run.manifest.extras['inventory_rows_raw_only'] == 3
    assert len(run.raw_captures) == 8
    assert all(g.reason == 'no_verified_capture_in_week' for g in run.gaps)


def test_bad_cdx_row_does_not_drop_valid_captures(tmp_path):
    body = html()
    valid = row('20190312120000', body)
    invalid = row('20190312130000', body, original='https://user@cdc.gov/measles/cases-outbreaks.html')
    run, calls = run_fake(tmp_path, [valid, invalid], {valid['timestamp']: body})
    assert len(run.records) == 1
    assert len(calls) == 2
    assert next(g for g in run.gaps if g.reason == 'invalid_origin').time_range == (
        '2019-03-12', '2019-03-12')
    assert any('#row=2' in (g.locator or '') for g in run.gaps)
