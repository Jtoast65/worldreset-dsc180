"""CBO 10-year budget projections archive: report day, repost notes and later copies, from
synthetic Wayback copies (tests/adapters/cbo_workbooks.py)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cbo_workbooks import UPDATE_2019, budget_book, save_copy

from worldreset.adapters.cbo_projections_archive_budget.adapter import (
    CboProjectionsArchiveBudgetAdapter,
)
from worldreset.core.models import Record

URL = "https://www.cbo.gov/system/files/2019-08/51118-2019-08-budgetprojections.xlsx"
REPOST = "On September 24, 2019, CBO reposted the file again to correct the deficit in Table 1-1."
AUGUST = datetime(2019, 8, 22, 3, 59, 59, 999999, tzinfo=UTC)        # end of 2019-08-21, New York
REPOSTED = datetime(2019, 9, 25, 3, 59, 59, 999999, tzinfo=UTC)      # end of 2019-09-24, New York


def entry(copies: list[str], *, report: str = UPDATE_2019) -> dict[str, Any]:
    return {"vintage": "2019-08", "url": URL, "report": {"title": report, "day": "2019-08-21"},
            "copies": copies}


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The 2019-08 file: the first copy, and the copy after CBO's 2019-09-24 repost."""
    first = save_copy(raw_root, URL, "20190903135617", "51118-2019-08.xlsx", budget_book())
    later = save_copy(raw_root, URL, "20190930185047", "51118-2019-08.xlsx",
                      budget_book(note=REPOST, deficit_2020=-900.0))
    return {"family": "51118", "files": [entry([first, later])]}


def _run(raw_root: Path, selection: dict[str, Any]):
    return CboProjectionsArchiveBudgetAdapter(raw_root, selection).run(run_id="test")


def _visible(records: list[Record], as_of: datetime, **match: Any) -> list[Record]:
    """The latest visible version of each key at ``as_of``, as a search shows it."""
    latest: dict[str, Record] = {}
    for record in sorted(records, key=lambda r: r.available_at):
        if record.available_at <= as_of and all(record.payload.get(k) == v for k, v in match.items()):
            latest[record.logical_key] = record
    return list(latest.values())


def test_report_day_and_repost_versions(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    deficit = {"table": "1-1", "line": "Deficit (-) or Surplus", "unit": "billions of dollars", "period": "2020"}
    versions = sorted((r for r in run.records if all(r.payload.get(k) == v for k, v in deficit.items())),
                      key=lambda r: r.available_at)
    assert [(r.payload["value"], r.available_at, r.payload["posted"]) for r in versions] == [
        (-892.0, AUGUST, "2019-08-21"), (-900.0, REPOSTED, "2019-09-24")]
    assert versions[0].logical_key == versions[1].logical_key
    assert "posted=2019-09-24" in versions[1].availability.reference
    # An As-of in early September returns the August values; the Example returns the repost, and
    # one microsecond before it opens the August value is still the latest.
    assert [r.payload["value"] for r in _visible(run.records, datetime(2019, 9, 1, tzinfo=UTC), **deficit)] == [-892.0]
    example = datetime(2019, 9, 25, 4, 0, tzinfo=UTC)
    assert [r.payload["value"] for r in _visible(run.records, example, **deficit)] == [-900.0]
    assert [r.payload["value"] for r in _visible(run.records, REPOSTED - timedelta(microseconds=1), **deficit)] == [-892.0]
    # Unchanged values keep one version; the percent-of-GDP line with the same label is its own key.
    assert len([r for r in run.records if r.payload["line"] == "Individual income taxes"]) == 6
    assert {r.payload["section"] for r in run.records if r.payload["line"] == "Individual income taxes"} == {"Revenues"}
    gdp = [r for r in run.records if r.payload["unit"] == "percent of GDP" and r.payload["period"] == "2020"]
    assert [r.payload["value"] for r in gdp] == [-4.0]
    total = [r for r in run.records if r.payload["period"] == "2020-2024" and r.payload["line"] == "Deficit (-) or Surplus"]
    assert total and total[0].payload["fiscal_year"] is None
    assert not run.gaps


def test_note_in_first_copy_opens_its_table_at_the_note_day(tmp_path: Path) -> None:
    note = "Table 1-1 corrected Aug 28"
    first = save_copy(tmp_path, URL, "20190903135617", "51118-2019-08.xlsx", budget_book(note=note))
    run = _run(tmp_path, {"files": [entry([first])]})
    assert {r.available_at for r in run.records} == {datetime(2019, 8, 29, 3, 59, 59, 999999, tzinfo=UTC)}
    assert [g.reason for g in run.gaps] == ["values_before_correction_not_archived:2019-08:1-1"]


def test_note_naming_no_table_moves_the_whole_file(tmp_path: Path) -> None:
    first = save_copy(tmp_path, URL, "20190903135617", "51118-2019-08.xlsx",
                      budget_book(note="This file was updated on August 30, 2019."))
    run = _run(tmp_path, {"files": [entry([first])]})
    assert {r.payload["posted"] for r in run.records} == {"2019-08-30"}
    assert not run.gaps


def test_unexplained_change_is_a_gap_and_relabels_and_added_lines(tmp_path: Path) -> None:
    first = save_copy(tmp_path, URL, "20190903135617", "51118-2019-08.xlsx", budget_book())
    later = save_copy(tmp_path, URL, "20190930185047", "51118-2019-08.xlsx",
                      budget_book(deficit_2020=-900.0, debt_label="Debt held by the public", extra_line=True))
    run = _run(tmp_path, {"files": [entry([first, later])]})
    assert [g.reason.split(":")[0] for g in run.gaps] == ["changed_value_without_note"]
    assert not [r for r in run.records if r.payload["line"] == "Debt held by the public"]   # label only
    added = [r for r in run.records if r.payload["line"].startswith("Memorandum")]
    assert added and {r.available_at for r in added} == {datetime(2019, 9, 30, 18, 50, 47, tzinfo=UTC)}
    assert added[0].availability.basis == "exact_payload_capture"


def test_truncated_copy_and_other_report_are_gaps(tmp_path: Path) -> None:
    whole = budget_book()
    cut = save_copy(tmp_path, URL, "20190901000000", "51118-2019-08.xlsx", whole[: len(whole) // 2])
    first = save_copy(tmp_path, URL, "20190903135617", "51118-2019-08.xlsx", whole)
    run = _run(tmp_path, {"files": [entry([cut, first])]})
    assert [g.reason for g in run.gaps] == ["truncated_copy:2019-08"]
    assert {r.available_at for r in run.records} == {AUGUST}
    other = _run(tmp_path, {"files": [entry([first], report="The Budget and Economic Outlook: 2019 to 2029")]})
    assert not other.records and [g.reason for g in other.gaps] == ["contents_names_other_report:2019-08"]


def test_missing_copy_is_a_gap(tmp_path: Path) -> None:
    run = _run(tmp_path, {"files": [entry(["wayback/20190903135617/51118-2019-08.xlsx"])]})
    assert [g.reason for g in run.gaps] == ["missing_copy:2019-08", "no_complete_copy:2019-08"]


def test_real_sample_2019_08_repost() -> None:
    """The real copies in samples/: the Table 1-1 values CBO corrected on 2019-09-24."""
    root = Path(__file__).resolve().parents[2] / "samples" / "cbo-projections-archive-budget"
    run = _run(root, json.loads((root / "selection.json").read_text()))
    match = {"table": "1-1", "section": "Deficit (-) or Surplus", "line": "On-budget",
             "unit": "billions of dollars", "period": "2021"}
    assert [r.payload["value"] for r in _visible(run.records, datetime(2019, 9, 1, tzinfo=UTC), **match)] == [-983.201]
    assert [r.payload["value"] for r in _visible(run.records, datetime(2019, 9, 25, 4, 0, tzinfo=UTC), **match)] == [-983.301]
    reposted = [r for r in run.records if r.payload["posted"] == "2019-09-24"]
    assert len(reposted) == 84 and {r.payload["table"] for r in reposted} == {"1-1"}
    assert {r.available_at for r in reposted} == {REPOSTED}
    # The first copy already says the Supplement to Table 1-4 was corrected on August 23.
    supplement = {r.available_at for r in run.records if r.payload["table"] == "1-4 Supplement"}
    assert supplement == {datetime(2019, 8, 24, 3, 59, 59, 999999, tzinfo=UTC)}
    assert [g.reason for g in run.gaps] == ["values_before_correction_not_archived:2019-08:1-4 Supplement"]
    # The total deficit did not change ("because the changes were offsetting").
    total = {"table": "1-1", "section": "", "line": "Deficit (-) or Surplus", "unit": "billions of dollars", "period": "2021"}
    assert [(r.payload["value"], r.available_at) for r in run.records
            if all(r.payload.get(k) == v for k, v in total.items())] == [(-1033.852, AUGUST)]
    debt = [r.payload for r in run.records if r.payload["table"] == "1-3" and r.payload["period"] == "2019"
            and r.payload["section"].startswith("Debt Held by the Public at the End")]
    assert {(p["line"], p["unit"]) for p in debt} == {("In billions of dollars", "billions of dollars"),
                                                       ("As a percentage of GDP", "percent of GDP")}


def sample_records(tmp_path: Path) -> list[Record]:
    return list(_run(tmp_path, write_sample(tmp_path)).records)
