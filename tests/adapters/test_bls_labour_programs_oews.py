"""BLS OEWS releases: the release text and the national estimates, from the real sample and files
made from it.

The sample (``samples/bls-labour-programs-oews``) holds the release of 2025-04-02 (May 2024
estimates) as bls.gov served it on 2026-12-01, the listing of BLS release archives, and
``oesm24nat.zip``, whose entries were written 2025-03-11, before the release; the selection
reads the all-occupations total and the 22 major groups.
"""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.bls_labour_programs_oews import title
from worldreset.adapters.bls_labour_programs_oews.adapter import BlsLabourProgramsOewsAdapter
from worldreset.adapters.capture import record_capture
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "bls-labour-programs-oews"
CAPTURED = datetime(2026, 12, 1, tzinfo=UTC)
ZIP = SAMPLE / "data" / "oesm24nat.zip"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample's files and selection, copied under ``raw_root``."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return BlsLabourProgramsOewsAdapter(raw_root, selection).run(run_id="test")


def _rezipped(raw_root: Path, written: tuple[int, ...]) -> None:
    """Replace the sample's zip with the same file written at ``written``."""
    with zipfile.ZipFile(ZIP) as source:
        body = source.read("oesm24nat/national_M2024_dl.xlsx")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        target.writestr(zipfile.ZipInfo("oesm24nat/national_M2024_dl.xlsx", written), body)
    path = raw_root / "data" / "oesm24nat.zip"
    path.unlink()
    (raw_root / "data" / "oesm24nat.zip.capture.json").unlink()
    record_capture(raw_root, "data/oesm24nat.zip",
                   "https://www.bls.gov/oes/special-requests/oesm24nat.zip", out.getvalue(),
                   captured_at=CAPTURED)


def test_the_release_and_its_estimates_open_at_10_eastern(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    assert run.gaps == ()
    # 10:00 a.m. EDT on 2025-04-02; the zip was written 2025-03-11.
    assert {r.available_at for r in run.records} == {datetime(2025, 4, 2, 14, 0, tzinfo=UTC)}
    kinds = [r.payload_kind for r in run.records]
    # 23 occupation rows (all occupations and 22 major groups) x 15 measures.
    assert (kinds.count("release"), kinds.count("release_table")) == (1, 23 * 15)
    release = next(r for r in run.records if r.payload_kind == "release")
    assert release.payload["title"] == "Occupational Employment and Wages, May 2024"
    assert "Production occupations had employment of 8.7 million" in release.payload["text"]
    assert "@" not in release.payload["text"]


def test_an_estimate_keeps_its_printed_value_and_marks(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    by_key = {r.logical_key: r for r in run.records}
    median = by_key["2024:00-0000:A_MEDIAN"]
    assert (median.payload["value"], median.payload["printed"], median.payload["unit"]) == (
        49500.0, "49500", "US dollars per year")
    assert by_key["2024:00-0000:TOT_EMP"].payload["value"] == 154187380.0
    top = by_key["2024:11-0000:H_PCT90"]
    assert (top.payload["value"], top.payload["printed"]) == (None, "#")
    assert top.payload["mark"].startswith("wage at or above the top of the range")
    assert title(median) == ("OEWS May 2024, All Occupations (00-0000): Annual median wage (or "
                             "the 50th percentile) 49500 US dollars per year")


def test_a_national_file_written_after_the_release_opens_at_the_end_of_that_day(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    _rezipped(tmp_path, (2026, 5, 15, 9, 0, 0))     # re-stamped on the next release day
    run = _run(tmp_path, selection)
    estimates = {r.available_at for r in run.records if r.payload_kind == "release_table"}
    assert estimates == {datetime(2026, 5, 16, 3, 59, 59, 999999, tzinfo=UTC)}
    assert {r.availability.precision for r in run.records if r.payload_kind == "release_table"} == {"day"}


def test_a_zip_without_the_national_file_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["releases"][0]["year"] = 2024
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        target.writestr("oesm24nat/readme.txt", "nothing")
    (tmp_path / "data" / "oesm24nat.zip").unlink()
    (tmp_path / "data" / "oesm24nat.zip.capture.json").unlink()
    record_capture(tmp_path, "data/oesm24nat.zip",
                   "https://www.bls.gov/oes/special-requests/oesm24nat.zip", out.getvalue(),
                   captured_at=CAPTURED)
    run = _run(tmp_path, selection)
    assert [r.payload_kind for r in run.records] == ["release"]
    assert run.gaps[0].reason.startswith("national_file_unreadable:ValueError")


def test_a_release_of_other_estimates_than_selected_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["releases"][0]["year"] = 2023
    run = _run(tmp_path, selection)
    assert run.records == ()
    assert [g.reason for g in run.gaps] == ["release_announces_may_2024_not_2023"]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: the release and its estimates."""
    return list(_run(tmp_path, write_sample(tmp_path)).records)
