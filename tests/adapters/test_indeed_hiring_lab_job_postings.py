"""Indeed Hiring Lab job postings: versions by first-parent commit, from the real sample and
small synthetic histories.

The sample (``samples/indeed-hiring-lab-job-postings``) holds the US national files of
``hiring-lab/job_postings_tracker`` at five commits on ``master``: the first old-method file
(2020-06-10), its next update (2020-06-18), the move to ``YoY_postings_trend_ratio_US.csv``
(2020-07-21), the first index file (pull request #7, merged 2021-02-04) and the update after it
(pull request #8, 2021-02-10).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters._indeed_hiring_lab import history
from worldreset.adapters.capture import record_capture
from worldreset.adapters.indeed_hiring_lab_job_postings import acquire as acquire_module
from worldreset.adapters.indeed_hiring_lab_job_postings import title
from worldreset.adapters.indeed_hiring_lab_job_postings.adapter import (
    IndeedHiringLabJobPostingsAdapter,
)
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "indeed-hiring-lab-job-postings"
CAPTURED = datetime(2026, 12, 1, tzinfo=UTC)
REPO = "https://github.com/hiring-lab/job_postings_tracker"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample's files and selection, copied under ``raw_root``."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return IndeedHiringLabJobPostingsAdapter(raw_root, selection).run(run_id="test")


def _versions(run: AdapterRun) -> dict[str, list[Record]]:
    found: dict[str, list[Record]] = {}
    for record in run.records:
        found.setdefault(record.logical_key, []).append(record)
    return found


def test_each_value_opens_at_the_commit_that_printed_it(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    assert run.gaps == ()
    versions = _versions(run)
    # 2020-06-05: first printed on 2020-06-18, revised by the 2020-07-21 file of a new name.
    day = versions["US:all:trend:total:2020-06-05"]
    assert [(r.vintage_key, r.available_at, r.payload["value"]) for r in day] == [
        ("1f4c96f", datetime(2020, 6, 18, 16, 45, 38, tzinfo=UTC), -32.4553324737521),
        ("91c26e5", datetime(2020, 7, 21, 22, 33, 58, tzinfo=UTC), -32.4645422729784)]
    # The first index file opens at the merge of pull request #7 (14:02:41 New York), not at
    # its branch's own commits (13:54 and 13:58).
    first = versions["US:all:index:new:2021-01-29"][0]
    assert first.available_at == datetime(2021, 2, 4, 19, 2, 41, tzinfo=UTC)
    assert (first.payload["value"], first.payload["unit"]) == (17.70911, "% change since 2020-02-01")
    assert title(first) == ("Indeed job postings index, United States (US), all sectors, new "
                            "postings, 2021-01-29: 17.70911 (commit 71a02cf)")


def test_an_unchanged_value_makes_no_version(tmp_path: Path) -> None:
    """2020-05-01 was printed the same on 2020-06-10, 2020-06-18 and in the renamed file of
    2020-07-21: one Record. The deletion of postings_trend_US.csv ends nothing it printed."""
    versions = _versions(_run(tmp_path, write_sample(tmp_path)))
    assert [r.vintage_key for r in versions["US:all:trend:total:2020-05-01"]] == ["17210ea"]
    counts: dict[str, int] = {}
    for records in versions.values():
        for record in records:
            counts[record.vintage_key] = counts.get(record.vintage_key, 0) + 1
    assert counts == {"17210ea": 118, "1f4c96f": 14, "91c26e5": 43, "71a02cf": 728, "e9f7503": 202}


# --- small synthetic histories ----------------------------------------------------------------

AGG = "US/aggregate_job_postings_US.csv"
SECTOR = "US/job_postings_by_sector_US.csv"
HEADER = "date,jobcountry,indeed_job_postings_index_SA,indeed_job_postings_index_NSA,variable\n"


def _history(raw_root: Path, commits: list[tuple[str, str, dict[str, str | None]]]) -> dict[str, Any]:
    """A selection of commits (sha, UTC time, {path: content, or None for a deletion})."""
    listed = []
    for sha, when, files in commits:
        entries = []
        for path, body in files.items():
            if body is None:
                entries.append({"path": path, "status": "D"})
                continue
            filename = f"{path}@{sha}"
            record_capture(raw_root, filename, f"https://raw.example/{sha}/{path}", body.encode(),
                           captured_at=CAPTURED)
            entries.append({"path": path, "status": "M", "filename": filename})
        listed.append({"commit": sha + "0" * 33, "committed_at": when, "files": entries})
    return {"repository": REPO, "branch": "master", "commits": listed}


def test_a_file_deleted_and_added_again_unchanged_makes_no_version(tmp_path: Path) -> None:
    """2021-03-09 deleted every file and added it back: rows printed the same are no change. A
    later revision is a version at its own commit; the deletion hides nothing."""
    rows = HEADER + "2021-03-01,US,90.1,88.2,total postings\n"
    selection = _history(tmp_path, [
        ("aaaaaaa", "2021-03-02T15:00:00Z", {AGG: rows}),
        ("bbbbbbb", "2021-03-09T15:00:00Z", {AGG: None}),
        ("ccccccc", "2021-03-09T15:05:00Z", {AGG: rows}),
        ("ddddddd", "2021-03-16T15:00:00Z", {AGG: HEADER + "2021-03-01,US,90.4,88.2,total postings\n"}),
    ])
    records = _run(tmp_path, selection).records
    assert [(r.vintage_key, r.available_at.isoformat(), r.payload["value"], r.payload["value_nsa"])
            for r in records] == [("aaaaaaa", "2021-03-02T15:00:00+00:00", 90.1, 88.2),
                                  ("ddddddd", "2021-03-16T15:00:00+00:00", 90.4, 88.2)]
    assert records[0].payload["unit"] == "index, 2020-02-01 = 100, seasonally adjusted"


def test_sector_rows_and_their_keys(tmp_path: Path) -> None:
    body = ("date,jobcountry,indeed_job_postings_index,variable,display_name\n"
            "2021-05-21,US,120.5,total postings,Software Development\n"
            "2021-05-21,US,98.0,new postings,Software Development\n")
    record = _run(tmp_path, _history(tmp_path, [("aaaaaaa", "2021-05-27T16:09:08Z", {SECTOR: body})])).records[0]
    assert record.logical_key == "US:Software Development:index:total:2021-05-21"
    assert {k: record.payload[k] for k in ("sector", "measure", "postings", "value", "value_nsa")} == {
        "sector": "Software Development", "measure": "index", "postings": "total", "value": 120.5,
        "value_nsa": None}


@pytest.mark.parametrize(("body", "reason"), [
    ("date,jobcountry,some_new_measure,variable\n2021-03-01,US,1.0,total postings\n", "unknown header"),
    (HEADER + "2021-03-01,CA,90.1,88.2,total postings\n", "names country 'CA'"),
    (HEADER + "2021-03-01,US,90.1,88.2\n", "number of cells"),
    (HEADER + "2021-03-01,US,90.1,88.2,total postings\n2021-03-01,US,90.2,88.2,total postings\n",
     "printed twice"),
])
def test_an_unreadable_file_is_a_gap_and_keeps_the_earlier_print(tmp_path: Path, body: str,
                                                                 reason: str) -> None:
    good = HEADER + "2021-03-01,US,90.1,88.2,total postings\n"
    run = _run(tmp_path, _history(tmp_path, [("aaaaaaa", "2021-03-02T15:00:00Z", {AGG: good}),
                                             ("bbbbbbb", "2021-03-09T15:00:00Z", {AGG: body})]))
    assert [r.vintage_key for r in run.records] == ["aaaaaaa"]
    assert [gap.locator for gap in run.gaps] == [f"{AGG}@bbbbbbb"]
    assert run.gaps[0].reason.startswith("file_unreadable:") and reason in run.gaps[0].reason


def test_a_window_of_days_states_its_frontier(tmp_path: Path) -> None:
    rows = HEADER + "2021-03-01,US,90.1,88.2,total postings\n"
    selection = {**_history(tmp_path, [("aaaaaaa", "2021-03-02T15:00:00Z", {AGG: rows})]),
                 "start_day": "2021-03-01", "end_day": "2021-03-03"}
    run = _run(tmp_path, selection)
    assert run.manifest.complete_coverage_frontier == datetime(2021, 3, 3, 23, 59, 59, 999999, tzinfo=UTC)


# --- acquire.py: the first-parent walk ----------------------------------------------------------

def _git(repo: Path, *args: str, when: str) -> None:
    env = {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.org", "PATH": "/usr/bin:/bin"}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def test_acquire_walks_the_first_parent_line_and_dates_a_pull_request_by_its_merge(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A pull request's own commit (made 2021-02-01) is published by its merge (2021-02-04): the
    file opens at the merge. Files the selection does not track are not captured."""
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "master", when="2021-01-01T00:00:00Z")
    (origin / "US").mkdir()
    (origin / AGG).write_text(HEADER + "2021-01-22,US,90.0,90.0,total postings\n")
    (origin / "README.md").write_text("tracker\n")
    _git(origin, "add", ".", when="2021-01-28T12:00:00-05:00")
    _git(origin, "commit", "-q", "-m", "first", when="2021-01-28T12:00:00-05:00")
    _git(origin, "checkout", "-q", "-b", "update", when="2021-02-01T09:00:00-05:00")
    (origin / AGG).write_text(HEADER + "2021-01-22,US,90.5,90.0,total postings\n")
    _git(origin, "commit", "-q", "-am", "update", when="2021-02-01T09:00:00-05:00")
    _git(origin, "checkout", "-q", "master", when="2021-02-04T14:02:41-05:00")
    _git(origin, "merge", "-q", "--no-ff", "-m", "Merge pull request", "update",
         when="2021-02-04T14:02:41-05:00")

    monkeypatch.setattr(acquire_module, "REPOSITORY", str(origin))
    monkeypatch.setattr(acquire_module, "CACHE", tmp_path / "cache")

    def download(url: str) -> bytes:
        sha, path = url.split("/")[-3], "/".join(url.split("/")[-2:])
        return subprocess.run(["git", "-C", str(origin), "show", f"{sha}:{path}"],
                              check=True, capture_output=True).stdout

    monkeypatch.setattr(history, "_download", download)
    raw = tmp_path / "raw"
    resolved = acquire_module.acquire(raw, {"start_day": "2021-01-01", "end_day": "2021-02-28"})
    assert [(c["committed_at"], [f["path"] for f in c["files"]]) for c in resolved["commits"]] == [
        ("2021-01-28T17:00:00Z", [AGG]), ("2021-02-04T19:02:41Z", [AGG])]
    records = _run(raw, resolved).records
    assert [(r.available_at.isoformat(), r.payload["value"]) for r in records] == [
        ("2021-01-28T17:00:00+00:00", 90.0), ("2021-02-04T19:02:41+00:00", 90.5)]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample (one payload kind, observation)."""
    return list(_run(tmp_path, write_sample(tmp_path)).records)
