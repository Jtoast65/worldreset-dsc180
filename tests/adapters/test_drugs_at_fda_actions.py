"""Drugs @ FDA- Applications & Submissions: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters.drugs_at_fda_actions.adapter import DrugsAtFdaActionsAdapter
from worldreset.core.models import Record


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Write a tiny synthetic Raw capture with record_capture() (adapters/capture.py) and return
    the selection that reads it. tests/adapters/test_registry.py runs the Adapter over it to
    check the Adapter-run Manifest."""
    raise NotImplementedError("write the sample's Raw captures and return its selection")


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    # Run the Adapter over the sample and assert each Record's exact available_at. Add cases
    # for a revision, a missing file (a Gap) and a time-zone or day boundary.
    run = DrugsAtFdaActionsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert run.records


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample, which should hold one of each payload kind:
    tests/adapters/test_registry.py checks that they read as SPEC.shape declares and that each
    filter field holds the type its catalog entry declares."""
    return list(DrugsAtFdaActionsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
