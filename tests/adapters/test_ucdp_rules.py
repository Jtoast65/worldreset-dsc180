"""UCDP leakage, scope, native formats and acquisition behavior; no network."""
import csv
import io
from datetime import UTC, datetime

import pytest
from ucdp_helpers import add_archive, write_sample

from worldreset.adapters._ucdp.adapter import monthly_bound
from worldreset.adapters._ucdp.tables import CANONICAL, read_rows
from worldreset.adapters.ucdp_annual.adapter import UcdpAnnualAdapter
from worldreset.adapters.ucdp_monthly.adapter import UcdpMonthlyAdapter
from worldreset.adapters.ucdp_quarterly.adapter import UcdpQuarterlyAdapter


def test_missing_or_modified_capture_is_a_gap_and_deletes_nothing(tmp_path):
    selection = write_sample(tmp_path, 'annual')
    (tmp_path/selection['releases'][1]['filename']).write_text('tampered')
    run = UcdpAnnualAdapter(tmp_path, selection).run(run_id='bad')
    assert len(run.records) == 2
    assert not any(r.payload_kind == 'tombstone' for r in run.records)
    assert any(g.reason.startswith('invalid_or_missing_capture:') for g in run.gaps)
    selection['releases'].append({'release': '27.1', 'filename': 'missing.csv'})
    run = UcdpAnnualAdapter(tmp_path, selection).run(run_id='missing')
    assert sum(g.reason.startswith('invalid_or_missing_capture:') for g in run.gaps) == 2


def test_partial_annual_sample_cannot_establish_tombstones(tmp_path):
    selection = write_sample(tmp_path, 'annual')
    for item in selection['releases']:
        item['complete'] = False
    run = UcdpAnnualAdapter(tmp_path, selection).run(run_id='partial')
    assert len(run.records) == 3
    assert all(r.payload_kind == 'row' for r in run.records)
    assert run.complete_coverage_frontier is None


def test_quarterly_new_year_resets_scope_without_deleting_previous_year(tmp_path):
    selection = write_sample(tmp_path, 'quarterly')
    selection['releases'][1]['release'] = '26.01.26.03'
    run = UcdpQuarterlyAdapter(tmp_path, selection).run(run_id='new-year')
    assert len(run.records) == 3
    assert all(r.payload_kind == 'row' for r in run.records)


@pytest.mark.parametrize(('release', 'expected'), [
    ('25.0.1', '2025-02-20T22:59:59+00:00'),
    ('26.0.8', '2026-09-20T21:59:59+00:00'),
    ('25.0.12', '2026-01-20T22:59:59+00:00'),
])
def test_stockholm_dst_and_december_rollover(release, expected):
    assert monthly_bound(release) == datetime.fromisoformat(expected)


def test_selected_publication_time_cannot_backdate_recovered_bytes(tmp_path):
    selection = write_sample(tmp_path, 'monthly')
    for item in selection['releases']:
        item['available_at'] = '2025-01-01T00:00:00Z'
    run = UcdpMonthlyAdapter(tmp_path, selection).run(run_id='backdate')
    assert min(r.available_at for r in run.records) == datetime(2026, 9, 1, tzinfo=UTC)
    assert all(r.availability.basis == 'exact_payload_capture' for r in run.records)
    assert sum(g.reason == 'historical_availability_unrecovered' for g in run.gaps) == 2


def test_download_without_public_evidence_emits_gaps_and_no_records(tmp_path):
    selection = write_sample(tmp_path, 'monthly')
    for item in selection['releases']:
        item.pop('archive')
        item['available_at'] = '2025-02-20T22:59:59Z'
    run = UcdpMonthlyAdapter(tmp_path, selection).run(run_id='no-public-evidence')
    assert not run.records
    assert [g.reason for g in run.gaps] == ['historical_availability_unrecovered']*2


@pytest.mark.parametrize(('family', 'adapter'), [
    ('monthly', UcdpMonthlyAdapter), ('quarterly', UcdpQuarterlyAdapter), ('annual', UcdpAnnualAdapter)])
def test_download_time_is_provenance_only_for_every_family(tmp_path, family, adapter):
    import json
    selection = write_sample(tmp_path, family)
    expected = [r.available_at for r in adapter(tmp_path, selection).run(run_id='before').records]
    for item in selection['releases']:
        path = tmp_path/(item['filename']+'.capture.json')
        data = json.loads(path.read_text())
        data['captured_at'] = '2030-01-01T00:00:00+00:00'
        path.write_text(json.dumps(data))
    actual = [r.available_at for r in adapter(tmp_path, selection).run(run_id='after').records]
    assert actual == expected
    assert all(t.year == 2026 and t.month == 9 for t in actual)


def test_conflicting_duplicate_ids_in_one_file_reject_the_entire_capture(tmp_path):
    from worldreset.adapters.capture import record_capture
    selection = write_sample(tmp_path, 'monthly')
    first = selection['releases'][0]
    body = (tmp_path/first['filename']).read_text()
    rows = list(csv.reader(io.StringIO(body)))
    rows.append([*rows[1]])
    rows[-1][3] = '99'
    stream = io.StringIO(newline='')
    csv.writer(stream).writerows(rows)
    record_capture(tmp_path, 'duplicate.csv', 'https://ucdp.uu.se/duplicate',
                   stream.getvalue().encode(), captured_at=datetime(2026, 9, 1, tzinfo=UTC))
    first['filename'] = 'duplicate.csv'
    selection['releases'] = [first]
    run = UcdpMonthlyAdapter(tmp_path, selection).run(run_id='duplicate')
    assert not run.records
    assert any('duplicate_id' in g.reason for g in run.gaps)


def test_headerless_2024_file_retains_first_event_boolean_and_quality_flags(tmp_path):
    row = {k: '' for k in CANONICAL}
    row.update(id='506696', active_year='true', date_start='2024-01-01', date_end='2024-01-01',
               best='3', low='3', high='2', latitude='1', longitude='2',
               source_headline=' A\u200bB\ufffd ')
    out = io.StringIO(newline='')
    csv.writer(out).writerow([row[k] for k in CANONICAL])
    path = tmp_path/'no-header.csv'
    path.write_text(out.getvalue())
    with pytest.raises(ValueError, match='unknown_headerless_schema'):
        read_rows(path)
    parsed = read_rows(path, original_filename='GEDEvent_v24_0_1.csv')['ucdp:506696']
    assert parsed['active_year'] == 1
    assert parsed['text'] == 'AB\ufffd'
    assert parsed['high'] == 2
    assert parsed['quality_flags'] == ['fatality_bounds_inconsistent',
                                       'replacement_character_in_source']


def test_growing_quarterly_capture_has_no_deletions_when_rows_unchanged(tmp_path):
    selection = write_sample(tmp_path, 'quarterly')
    run = UcdpQuarterlyAdapter(tmp_path, selection).run(run_id='vintages')
    values = [r for r in run.records if r.logical_key == 'ucdp:101']
    assert [r.payload['best'] for r in values] == [2, 3]
    assert values[0].available_at < values[1].available_at
    assert values[0].record_id != values[1].record_id


def test_conflicting_release_selection_does_not_choose_an_arbitrary_copy(tmp_path):
    selection = write_sample(tmp_path, 'monthly')
    selection['releases'].append(dict(selection['releases'][0]))
    run = UcdpMonthlyAdapter(tmp_path, selection).run(run_id='selection-conflict')
    assert [r.vintage_key for r in run.records] == ['25.0.2']
    assert any(g.reason == 'conflicting_release_selection' for g in run.gaps)


def test_later_date_correction_cannot_leave_an_old_selected_event_stale(tmp_path):
    from worldreset.adapters.capture import record_capture
    selection = write_sample(tmp_path, 'annual')
    second = selection['releases'][1]
    body = (tmp_path/second['filename']).read_text().replace('2025-01-01', '2016-01-01')
    record_capture(tmp_path, 'corrected.csv',
                   'https://ucdp.uu.se/downloads/candidateged/corrected.csv', body.encode(),
                   captured_at=datetime(2026, 9, 2, tzinfo=UTC))
    second['filename'] = 'corrected.csv'
    add_archive(tmp_path, second, body.encode(), '20260902000000')
    run = UcdpAnnualAdapter(tmp_path, selection).run(run_id='corrected-date')
    changes = [r for r in run.records if r.logical_key == 'ucdp:101']
    assert [r.payload['date_start'] for r in changes] == ['2025-01-01', '2016-01-01']


def test_empty_release_is_a_gap_not_a_snapshot_deleting_everything(tmp_path):
    from worldreset.adapters.capture import record_capture
    selection = write_sample(tmp_path, 'annual')
    filename = selection['releases'][1]['filename']
    header = (tmp_path/filename).read_text().splitlines()[0]+'\n'
    record_capture(tmp_path, 'empty.csv', 'https://ucdp.uu.se/empty', header.encode(),
                   captured_at=datetime(2026, 9, 2, tzinfo=UTC))
    selection['releases'][1]['filename'] = 'empty.csv'
    run = UcdpAnnualAdapter(tmp_path, selection).run(run_id='empty')
    assert len(run.records) == 2
    assert all(r.payload_kind == 'row' for r in run.records)
    assert any('empty_release_table' in g.reason for g in run.gaps)


def test_invalid_zip_crc_is_an_explicit_gap(tmp_path):
    import zipfile

    from worldreset.adapters.capture import record_capture
    selection = write_sample(tmp_path, 'annual')
    stream = io.BytesIO()
    body = (tmp_path/selection['releases'][0]['filename']).read_bytes()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_STORED) as archive:
        archive.writestr('events.csv', body)
    data = bytearray(stream.getvalue())
    offset = data.index(body)
    data[offset+5] ^= 1
    record_capture(tmp_path, 'bad.zip', 'https://ucdp.uu.se/bad.zip', bytes(data),
                   captured_at=datetime(2026, 9, 1, tzinfo=UTC))
    selection['releases'] = [{**selection['releases'][0], 'filename': 'bad.zip'}]
    run = UcdpAnnualAdapter(tmp_path, selection).run(run_id='crc')
    assert not run.records
    assert any(g.reason.startswith('invalid_or_missing_capture:') for g in run.gaps)
