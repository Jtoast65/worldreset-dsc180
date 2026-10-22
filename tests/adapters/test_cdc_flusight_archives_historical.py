"""Forecast Vintage and availability contract; synthetic Raw captures."""

from datetime import UTC, datetime
from pathlib import Path

from flusight_helpers import write_sample as make_sample

from worldreset.adapters.cdc_flusight_archives_historical.adapter import (
    CdcFlusightArchivesHistoricalAdapter,
)


def write_sample(raw_root: Path):
    return make_sample(raw_root, "historical")


def sample_records(tmp_path: Path):
    return list(
        CdcFlusightArchivesHistoricalAdapter(tmp_path, write_sample(tmp_path))
        .run(run_id="sample")
        .records
    )


def test_vintages_and_capture_fallback(tmp_path):
    run = CdcFlusightArchivesHistoricalAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert [r.payload["value"] for r in run.records] == [10, 12]
    assert run.records[0].logical_key == run.records[1].logical_key
    assert run.records[0].available_at == datetime(2026, 9, 1, tzinfo=UTC)
    assert run.records[1].available_at == datetime(2026, 9, 2, tzinfo=UTC)
    assert len(run.gaps) == 1
