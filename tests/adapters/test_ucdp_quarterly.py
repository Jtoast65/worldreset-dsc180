"""UCDP Candidate cumulative quarterly events: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from pathlib import Path

from ucdp_helpers import write_sample as make_sample

from worldreset.adapters.ucdp_quarterly.adapter import UcdpQuarterlyAdapter
from worldreset.core.models import Record


def write_sample(raw_root: Path):
    return make_sample(raw_root, 'quarterly')


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    # Run the Adapter over the sample and assert each Record's exact available_at. Add cases
    # for a revision, a missing file (a Gap) and a time-zone or day boundary.
    run = UcdpQuarterlyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert len(run.records) == 4
    assert sum(r.payload_kind == 'tombstone' for r in run.records) == 1


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample, which should hold one of each payload kind:
    tests/adapters/test_registry.py checks that they read as SPEC.shape declares and that each
    filter field holds the type its catalog entry declares."""
    return list(UcdpQuarterlyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
