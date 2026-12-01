"""Indeed Hiring Lab AI tracker: versions by first-parent commit, from the real sample and small
synthetic files.

The sample (``samples/indeed-hiring-lab-ai-tracker``) holds the AI file of ``hiring-lab/ai-tracker``
at two commits on ``main``: the first upload (2024-04-29, data to 2024-03-31) and pull request #1
(merged 2024-05-15), which renamed it to data to 2024-04-30 and revised earlier days. Each file
holds every country; the selection keeps the US rows.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.indeed_hiring_lab_ai_tracker import title
from worldreset.adapters.indeed_hiring_lab_ai_tracker.adapter import (
    IndeedHiringLabAiTrackerAdapter,
    day,
)
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "indeed-hiring-lab-ai-tracker"
CAPTURED = datetime(2026, 12, 1, tzinfo=UTC)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample's files and selection, copied under ``raw_root``."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return IndeedHiringLabAiTrackerAdapter(raw_root, selection).run(run_id="test")


def test_the_first_upload_and_its_revision_open_at_their_commits(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    assert run.gaps == ()
    versions: dict[str, list[Record]] = {}
    for record in run.records:
        versions.setdefault(record.logical_key, []).append(record)
    # Daily US shares from 2019-01-01 to 2024-03-31 at the upload; the pull request adds April
    # and reprints 948 earlier days with other values.
    assert len(versions) == 1917 + 30
    revised = versions["US:AI:all:2019-01-29"]
    assert [(r.vintage_key, r.available_at, r.payload["value"]) for r in revised] == [
        ("963076f", datetime(2024, 4, 29, 18, 27, 56, tzinfo=UTC), 1.707801623),
        ("1202f32", datetime(2024, 5, 15, 13, 52, 3, tzinfo=UTC), 1.707801733)]
    assert [r.vintage_key for r in versions["US:AI:all:2019-01-01"]] == ["963076f"]
    assert {r.payload["country"] for r in run.records} == {"US"}
    assert title(revised[0]) == ("Indeed AI tracker, United States (US): share of job postings "
                                 "mentioning AI or GenAI, 2019-01-29: 1.707801623% (commit 963076f)")


@pytest.mark.parametrize(("printed", "expected"), [
    ("1/1/19", "2019-01-01"), ("28/1/19", "2019-01-28"), ("1/2/19", "2019-02-01"),
    ("31/8/24", "2024-08-31"), ("2024-09-30", "2024-09-30"),
])
def test_dates_are_day_month_year_in_the_2024_files(printed: str, expected: str) -> None:
    """The 2024 files print 28/1/19 for 28 January 2019, so 1/2/19 is 1 February, never 2 January."""
    assert day(printed) == expected


def _one_commit(raw_root: Path, path: str, body: str) -> dict[str, Any]:
    filename = f"{path}@aaaaaaa"
    record_capture(raw_root, filename, f"https://raw.example/{path}", body.encode(), captured_at=CAPTURED)
    return {"repository": "https://github.com/hiring-lab/ai-tracker", "branch": "main",
            "commits": [{"commit": "a" * 40, "committed_at": "2025-06-18T14:28:29Z",
                         "files": [{"path": path, "status": "M", "filename": filename}]}]}


def test_the_genai_file_by_category_keys_each_category(tmp_path: Path) -> None:
    body = ("date,jobcountry,normtitlecategory_consistent,GenAI_share_postings\n"
            "2025-06-01,US,Software Development,1.5\n2025-06-01,US,Nursing,0.01\n")
    records = _run(tmp_path, _one_commit(tmp_path, "GenAI_posting.csv", body)).records
    assert [(r.logical_key, r.payload["measure"], r.payload["value"]) for r in records] == [
        ("US:GenAI:Software Development:2025-06-01", "GenAI", 1.5),
        ("US:GenAI:Nursing:2025-06-01", "GenAI", 0.01)]


def test_an_unknown_header_is_a_gap(tmp_path: Path) -> None:
    run = _run(tmp_path, _one_commit(tmp_path, "AI_posting.csv",
                                     "date,jobcountry,AI_share_postings,new_column\n2025-06-01,US,7.1,x\n"))
    assert run.records == ()
    assert [gap.locator for gap in run.gaps] == ["AI_posting.csv@aaaaaaa"]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample (one payload kind, observation)."""
    return list(_run(tmp_path, write_sample(tmp_path)).records)
