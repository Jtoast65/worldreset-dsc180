"""Check real UCDP sample searches after build-mini-world.py, including archived availability."""
import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from worldreset.adapters.registry import run_adapter
from worldreset.research.models import SearchRequest
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore

ROOT = Path(__file__).resolve().parents[1]


def check(data_root):
    service = ResearchService(RecordStore(data_root))
    result = {}
    for source in ['ucdp-monthly', 'ucdp-quarterly', 'ucdp-annual']:
        run = run_adapter(source, ROOT/'samples'/source, run_id='check-real-vintages')
        early, late = sorted(run.records, key=lambda r:r.native_order)

        def search(when, versions='latest', *, source_id=source, event_id=early.logical_key):
            return service.search(SearchRequest(
                context={'as_of': when}, source=source_id, versions=versions,
                filters={'event_id': event_id}))

        first_open = min(early.available_at, late.available_at)
        both_open = max(early.available_at, late.available_at)
        assert search(first_open-timedelta(microseconds=1))['total'] == 0
        for record in [early, late]:
            assert record.record_id in search(record.available_at, 'all')['record_ids']
            assert record.record_id not in search(
                record.available_at-timedelta(microseconds=1), 'all')['record_ids']
        assert search(both_open)['record_ids'] == [late.record_id]
        assert set(search(both_open, 'all')['record_ids']) == {early.record_id, late.record_id}
        result[source] = {'first_recovered_vintage': early.vintage_key,
                          'first_recovered_available_at': early.available_at.isoformat(),
                          'first_recovered_best': early.payload['best'],
                          'later_vintage': late.vintage_key,
                          'later_available_at': late.available_at.isoformat(),
                          'later_best': late.payload['best'],
                          'first_print_verified': False, 'search_and_time_gates': 'pass'}
        if source == 'ucdp-monthly':
            historical = datetime(2025, 4, 19, tzinfo=UTC)
            response = search(historical)
            assert response['record_ids'] == [late.record_id]
            result[source]['historical_query'] = {'as_of': historical.isoformat(),
                                                  'record_ids': response['record_ids']}
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', type=Path, required=True)
    print(json.dumps(check(parser.parse_args().data_root), indent=2))
