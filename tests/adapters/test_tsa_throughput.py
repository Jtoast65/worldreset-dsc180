"""TSA checkpoint throughput: the real sample (samples/tsa-throughput: the 2020 table of
2020-03-21, the rolling 2021 table of 2021-01-15, the 2025 year end) and copies made from it."""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.tsa_throughput.acquire import PAGES
from worldreset.adapters.tsa_throughput.adapter import TsaThroughputAdapter
from worldreset.adapters.wayback import copy_url, read_copy
from worldreset.core.models import TOMBSTONE, AdapterRun, Record

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "tsa-throughput"
ROLLING = "wayback/20210115143158/passenger-throughput.html"       # the 2021 table, 200 rows
LATE_2025 = "wayback/20251228040213/passenger-volumes.html"         # still ends at 12/22/2025
YEAR_2025 = "wayback/20260102170416/passenger-volumes-2025.html"    # /2025: all of 2025
NOW = datetime(2026, 11, 13, tzinfo=UTC)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample (samples/tsa-throughput); its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the real sample."""
    return list(_run(tmp_path, write_sample(tmp_path)).records)


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return TsaThroughputAdapter(raw_root, selection).run(run_id="test")


def _versions(run: AdapterRun, day: str) -> list[tuple[datetime, int, bool]]:
    """A day's Records in time order: (available_at, travelers, first_captured)."""
    return sorted((record.available_at, record.payload["travelers"], record.payload["first_captured"])
                  for record in run.records if record.logical_key == day)


def _page(raw_root: Path, filename: str) -> str:
    return read_copy(partial(load_capture, raw_root), filename).decode()


def _save_copy(raw_root: Path, served: str, page: str, *, requested: str | None = None) -> str:
    """A copy of the main page saved as capture_copy saves one: under the capture the Archive
    served, which a redirect makes differ from the one ``requested``."""
    url = copy_url(served, PAGES["passenger-volumes"])
    asked = copy_url(requested, PAGES["passenger-volumes"]) if requested else url
    name = f"wayback/{served}/passenger-volumes.html"
    record_capture(raw_root, name, asked, page.encode(), captured_at=NOW, content_type="text/html",
                   final_url=url)
    record_capture(raw_root, f"{name}.headers.json", asked, b'{"content-type": "text/html"}\n',
                   captured_at=NOW, content_type="application/json", final_url=url)
    return name


def _without_row(page: str, day: str) -> str:
    """The page without the table row dated ``day`` (M/D/YYYY)."""
    row = re.compile(rf"<tr\b(?:(?!</tr>).)*?>\s*{re.escape(day)}\s*</td>.*?</tr>", re.DOTALL)
    cut, count = row.subn("", page)
    assert count == 1, f"{count} rows dated {day}"
    return cut


def test_each_cell_is_the_day_of_its_column_year(tmp_path: Path) -> None:
    """The rolling 2021 table (Finding 1): row 6/29/2020 has a blank 2021 cell and its "2020"
    cell is 2020-06-29 itself, its "2019" cell 2019-07-01 (the same weekday). The cell index rule
    stored 625,235 (a 2020 count) under 2019-07-01 and 2,455,536 under 2018-07-02."""
    run = _run(tmp_path, write_sample(tmp_path))
    opened = datetime(2021, 1, 15, 14, 31, 58, tzinfo=UTC)
    assert _versions(run, "2020-06-29") == [(opened, 625_235, True)]
    assert _versions(run, "2019-07-01") == [(opened, 2_455_536, True)]
    # The row of 1/1/2021: its 2020 cell is 2020-01-03 (a Friday), its 2019 cell 2019-01-04.
    assert _versions(run, "2021-01-01") == [(opened, 805_990, True)]
    assert _versions(run, "2020-01-03") == [(opened, 2_311_732, True)]
    assert all(record.logical_key >= "2019-01-01" for record in run.records)


def test_a_cell_whose_day_leaves_its_column_year_is_dropped(tmp_path: Path) -> None:
    """Rows dated Dec 30-31, 2020: their "2019" cells would be 2020-01-01 and 2020-01-02, which
    are not in 2019; TSA's alignment there is not stable, so the days get no Record from them.
    No copy of the sample prints those days anywhere else: each is a Gap."""
    run = _run(tmp_path, write_sample(tmp_path))
    assert not _versions(run, "2020-01-01") and not _versions(run, "2020-01-02")
    assert sorted(gap.reason for gap in run.gaps) == ["never_captured:2020-01-01",
                                                      "never_captured:2020-01-02"]
    assert {gap.time_range for gap in run.gaps} == {("2020-01-01", "2020-01-01"),
                                                    ("2020-01-02", "2020-01-02")}
    # Row 12/29/2020's 2019 cell stays in 2019, and the rows' own 2020 cells are kept. The /2019
    # copy of 2025-12-30 revises 2019-12-31.
    assert [count for _, count, _ in _versions(run, "2019-12-31")] == [2_009_880, 2_073_706]
    assert [count for _, count, _ in _versions(run, "2020-12-31")] == [874_406]


def test_the_2020_weekday_pair(tmp_path: Path) -> None:
    """The first table: a day and the same weekday one year earlier, opening at the capture.
    The 2019 counts of that first table were revised by 2020-04-02 (the same cell then reads
    2,513,231); in the sample the revision first shows on the /2019 copy of 2025-12-30."""
    run = _run(tmp_path, write_sample(tmp_path))
    opened = datetime(2020, 3, 21, 2, 3, 24, tzinfo=UTC)
    assert _versions(run, "2020-03-19") == [(opened, 623_608, True)]
    assert _versions(run, "2019-03-21") == [(opened, 2_439_912, True),
                                            (datetime(2025, 12, 30, 3, 15, 58, tzinfo=UTC), 2_513_231, False)]


def test_year_end_days_open_at_the_first_copy_that_prints_them(tmp_path: Path) -> None:
    """TSA did not update over Christmas 2025: the main page still ends at 12/22 on 2025-12-28,
    and on 2026-01-05 holds only 2026. 12/23-12/31 first appear on /2025, captured 2026-01-02
    17:04:16 UTC, which also revises 12/22 (2,794,244 -> 2,795,090). Nothing opens earlier."""
    run = _run(tmp_path, write_sample(tmp_path))
    late = datetime(2025, 12, 28, 4, 2, 13, tzinfo=UTC)
    year_page = datetime(2026, 1, 2, 17, 4, 16, tzinfo=UTC)
    assert _versions(run, "2025-12-22") == [(late, 2_794_244, True), (year_page, 2_795_090, False)]
    assert _versions(run, "2025-12-23") == [(year_page, 2_822_653, True)]
    for day in range(23, 32):
        assert [opened for opened, _, _ in _versions(run, f"2025-12-{day}")] == [year_page]
    record = next(record for record in run.records if record.logical_key == "2025-12-23")
    assert record.record_id == "tsa-throughput:2025-12-23:2026-01-02T17:04:16Z"
    assert record.provenance["url"] == copy_url("20260102170416", "https://www.tsa.gov/travel/passenger-volumes/2025")
    assert record.availability.basis == "exact_payload_capture"


def test_a_day_that_leaves_the_page_keeps_its_value(tmp_path: Path) -> None:
    """Finding 2: the page shows a window of rows, and a day that scrolls off is not deleted
    (no tombstone); a later copy that prints the same value again adds no version."""
    selection = write_sample(tmp_path)
    page = _page(tmp_path, LATE_2025)
    selection["copies"] += [_save_copy(tmp_path, "20251229000000", _without_row(page, "12/22/2025")),
                            _save_copy(tmp_path, "20251230000000", page)]
    run = _run(tmp_path, selection)
    assert not [record for record in run.records if record.payload_kind == TOMBSTONE]
    assert [count for _, count, _ in _versions(run, "2025-12-22")] == [2_794_244, 2_795_090]


def test_versions_follow_capture_time_not_selection_order(tmp_path: Path) -> None:
    """The first Record of a day is the earliest copy that prints it, wherever the selection
    lists that copy."""
    selection = write_sample(tmp_path)
    selection["copies"].reverse()
    run = _run(tmp_path, selection)
    assert [first for _, _, first in _versions(run, "2025-12-22")] == [True, False]


def test_a_copy_opens_at_the_capture_the_archive_served(tmp_path: Path) -> None:
    """Finding 3: a request for 2025-12-27 23:00 that the Archive answered with its capture of
    2025-12-28 04:02:13 opens at 04:02:13, never at the time asked for."""
    selection = write_sample(tmp_path)
    page = _page(tmp_path, LATE_2025)
    shutil.rmtree(tmp_path / "wayback" / "20251228040213")
    selection["copies"].remove(LATE_2025)
    selection["copies"].append(_save_copy(tmp_path, "20251228040213", page, requested="20251227230000"))
    run = _run(tmp_path, selection)
    assert _versions(run, "2025-12-22")[0] == (datetime(2025, 12, 28, 4, 2, 13, tzinfo=UTC), 2_794_244, True)


@pytest.mark.parametrize(("change", "reason"), [
    (lambda page: page.replace("2,794,244", "n/a"), "unknown_layout:cell 'n/a' on row 12/22/2025"),
    (lambda page: page.replace(">Numbers<", ">Travelers<"), "unknown_layout:column 'Travelers'"),
    (lambda page: page.replace("12/21/2025", "12/22/2025"), "unknown_layout:two counts for 2025-12-22"),
])
def test_a_copy_that_cannot_be_read_cell_by_cell_is_a_gap(tmp_path: Path, change, reason) -> None:
    """Finding 7: anything but a blank cell or a count, an unknown header, or two counts for
    one day: the copy gives no Record and is a Gap; the other copies still count."""
    selection = write_sample(tmp_path)
    selection["copies"].append(_save_copy(tmp_path, "20251227000000", change(_page(tmp_path, LATE_2025))))
    run = _run(tmp_path, selection)
    assert [gap.locator for gap in run.gaps if gap.reason.startswith(reason)] == [
        "wayback/20251227000000/passenger-volumes.html"]
    assert _versions(run, "2025-12-22")[0][0] == datetime(2025, 12, 28, 4, 2, 13, tzinfo=UTC)


def test_missing_and_unserved_copies_are_gaps(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    shutil.rmtree(tmp_path / "wayback" / "20260102170416")
    selection["unserved"].append(copy_url("20260103000000", "https://www.tsa.gov/travel/passenger-volumes"))
    run = _run(tmp_path, selection)
    assert [gap.locator for gap in run.gaps if gap.reason == "capture_missing"] == [YEAR_2025]
    assert [gap.reason for gap in run.gaps if gap.locator == selection["unserved"][-1]] == ["copy_not_served"]
    # Without /2025 the last nine days of 2025 are on no copy.
    assert {gap.reason for gap in run.gaps if gap.reason.startswith("never_captured:2025")} == {
        f"never_captured:2025-12-{day}" for day in range(23, 32)}


def test_the_sample_run(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    manifest = run.manifest
    assert manifest.counts.emitted_records == len(run.records) == 22
    assert manifest.counts.gaps_by_reason == {"never_captured": 2}
    assert manifest.extras["layouts"] == {
        "Date | 2021 Traveler Throughput | 2020 Traveler Throughput | 2019 Traveler Throughput": 1,
        "Date | Numbers": 4,
        "Date | Total Traveler Throughput | Total Traveler Throughput (1 Year Ago - Same Weekday)": 3}
    assert manifest.discovery_cursor == "2026-01-05"
    assert ROLLING in {entry.locator for entry in manifest.raw_captures}
