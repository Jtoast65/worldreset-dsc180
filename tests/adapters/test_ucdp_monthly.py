"""UCDP Candidate monthly events: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from ucdp_helpers import write_sample as make_sample

from worldreset.adapters.ucdp_monthly.adapter import UcdpMonthlyAdapter
from worldreset.core.models import Record


def write_sample(raw_root: Path):
    return make_sample(raw_root, 'monthly')


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    # Run the Adapter over the sample and assert each Record's exact available_at. Add cases
    # for a revision, a missing file (a Gap) and a time-zone or day boundary.
    run = UcdpMonthlyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert len(run.records) == 3
    assert run.records[0].available_at == datetime(2026, 9, 1, tzinfo=UTC)
    assert not any(r.payload_kind == 'tombstone' for r in run.records)
    assert [r.payload['best'] for r in run.records if r.logical_key == 'ucdp:101'] == [2, 3]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample, which should hold one of each payload kind:
    tests/adapters/test_registry.py checks that they read as SPEC.shape declares and that each
    filter field holds the type its catalog entry declares."""
    return list(UcdpMonthlyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
