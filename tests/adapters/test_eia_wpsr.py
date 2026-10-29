"""EIA Weekly Petroleum Status Report: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_wpsr.adapter import EiaWpsrAdapter
from worldreset.core.models import Record

CAPTURED = datetime(2026, 10, 28, tzinfo=UTC)
BASE = "https://www.eia.gov/petroleum/supply/weekly/archive"
SCHEDULE = """<p>The standard release time and day of the week will be at 10:30 a.m. eastern time on
Wednesday with the following exceptions. All times are eastern.</p><table>
<tr><th>Data for the week ending</th><th>Alternate release date</th><th>Release day</th><th>Release time</th></tr>
<tr><td>November 7, 2025</td><td>November 13, 2025</td><td>Thursday</td><td>12:00 p.m.</td><td>Veterans Day</td></tr>
<tr><td>December 19, 2025</td><td>December 29, 2025</td><td>Monday</td><td>5:00 p.m.</td><td>Christmas</td></tr>
</table>"""
TABLE1 = {
    "2025_12_29": '"STUB_1","12/19/25","12/12/25","Difference","Percent Change","12/20/24","Difference","Percent Change"\n'
                  '"Crude Oil","838.353","835.081","3.273","0.400","818.810","19.544","2.400"\n',
    "2025_12_31": '"STUB_1","12/26/25","12/19/25","Difference","Percent Change","12/27/24","Difference","Percent Change"\n'
                  '"Crude Oil","840.100","838.400","1.700","0.200","819.000","21.100","2.600"\n'
                  # A second block with its own header, and the DOS end-of-file mark some files end with.
                  '"STUB_1","STUB_2","12/26/25","12/19/25","Difference"\n'
                  '"Crude Oil Supply ","(1)     Domestic Production","13,827","13,825","2"\n"\x1a"\n',
    "2025_11_13": '"STUB_1","11/7/25","10/31/25","Difference","Percent Change","11/8/24","Difference","Percent Change"\n'
                  '"Crude Oil","830.000","829.000","1.000","0.100","810.000","20.000","2.500"\n',
    "2022_06_17_data": '"STUB_1","6/17/22","6/10/22","Difference","Percent Change","6/18/21","Difference","Percent Change"\n'
                       '"Crude Oil","1,095.0","1,093.0","2.0","0.2","1,100.0","-5.0","-0.5"\n',
}
TABLE9 = ('"STUB_1","STUB_2","12/26/25","12/19/25","12/27/24","12/29/23"\n'
          '"Crude Oil Production ","Domestic Production","13,814","13,834","13,493","13,200"\n'
          '"Crude Oil Production ","Alaska","420","425","444","439"\n')


def _capture(raw_root: Path, filename: str, url: str, body: str | bytes) -> None:
    record_capture(raw_root, filename, url, body if isinstance(body, bytes) else body.encode(),
                   captured_at=CAPTURED)


def _issue(raw_root: Path, folder: str, release_line: str) -> None:
    year = folder[:4]
    _capture(raw_root, f"{folder}/wpsr_{folder}.php", f"{BASE}/{year}/{folder}/wpsr_{folder}.php",
             f"<p>Data for week ending ... | Release Date: {release_line} | full report</p>")
    _capture(raw_root, f"{folder}/table1.csv", f"{BASE}/{year}/{folder}/csv/table1.csv", TABLE1[folder])


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The Monday 17:00 exception issue, the regular Wednesday issue after it (whose prior-week
    column revises the first) and its table 9, which has two stub columns."""
    _capture(raw_root, "schedule/live-20261028/schedule.php",
             "https://www.eia.gov/petroleum/supply/weekly/schedule.php", SCHEDULE)
    _issue(raw_root, "2025_12_29", "December 29, 2025")
    _issue(raw_root, "2025_12_31", "December 31, 2025")
    _capture(raw_root, "2025_12_31/table9.csv", f"{BASE}/2025/2025_12_31/csv/table9.csv", TABLE9)
    return {"issues": ["2025_12_29", "2025_12_31"], "tables": [1, 9],
            "schedules": ["schedule/live-20261028/schedule.php"]}


def _by_id(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.record_id: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = EiaWpsrAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_id(run.records)
    first = records["eia-wpsr:table1:Crude Oil:2025_12_29"]
    later = records["eia-wpsr:table1:Crude Oil:2025_12_31"]
    # The schedule's exception: Monday 2025-12-29 at 17:00 New York (22:00 UTC).
    assert first.available_at == datetime(2025, 12, 29, 22, 0, tzinfo=UTC)
    assert first.availability.reference.endswith("#alternate_release=2025-12-29T17:00")
    # The standard rule: Wednesday at 10:30 New York.
    assert later.available_at == datetime(2025, 12, 31, 15, 30, tzinfo=UTC)
    # The first print of week 12-19 and its revision, the next issue's prior-week column.
    assert (first.payload["week_ending"], first.payload["current"]) == ("2025-12-19", "838.353")
    assert (later.payload["prior_week"], later.payload["prior"]) == ("2025-12-19", "838.400")
    assert first.logical_key == later.logical_key and first.native_order < later.native_order
    assert later.payload["header"][:3] == ["12/26/25", "12/19/25", "Difference"]
    assert later.payload["values"][4] == "819.000" and later.payload["table"] == 1
    # Two stub columns make one line; the current week comes from table 1.
    alaska = records["eia-wpsr:table9:Crude Oil Production | Alaska:2025_12_31"].payload
    assert (alaska["week_ending"], alaska["current"], alaska["prior"]) == ("2025-12-26", "420", "425")
    # A second block in one file reads under its own header; the end-of-file mark is no Record.
    supply = records["eia-wpsr:table1:Crude Oil Supply | (1) Domestic Production:2025_12_31"].payload
    assert (supply["header"], supply["current"], supply["prior"]) == (["12/26/25", "12/19/25", "Difference"],
                                                                      "13,827", "13,825")
    # The first issue has no table 9: a Gap, the rest of the issue still reads.
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("2025_12_29/table9.csv", "file_missing:FileNotFoundError")]
    assert len(run.records) == 5


def test_a_thursday_exception_and_an_off_schedule_issue(tmp_path: Path) -> None:
    write_sample(tmp_path)
    _issue(tmp_path, "2025_11_13", "November 13, 2025")
    _issue(tmp_path, "2022_06_17_data", "June 29, 2022")
    run = EiaWpsrAdapter(tmp_path, {"issues": ["2025_11_13", "2022_06_17_data"], "tables": [1],
                                    "schedules": ["schedule/live-20261028/schedule.php"]}).run(run_id="t")
    records = _by_id(run.records)
    assert records["eia-wpsr:table1:Crude Oil:2025_11_13"].available_at == datetime(2025, 11, 13, 17, 0, tzinfo=UTC)
    # Released with the 2022-06-29 issue, at no scheduled time: the end of that day.
    outage = records["eia-wpsr:table1:Crude Oil:2022_06_17_data"]
    assert outage.available_at == datetime(2022, 6, 30, 3, 59, 59, 999999, tzinfo=UTC)
    assert (outage.availability.precision, outage.payload["issue_date"]) == ("day", "2022-06-29")
    assert outage.payload["week_ending"] == "2022-06-17"


def test_without_a_schedule_copy_a_release_is_gated_at_the_end_of_its_day(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["schedules"] = []
    records = _by_id(EiaWpsrAdapter(tmp_path, selection).run(run_id="t").records)
    assert records["eia-wpsr:table1:Crude Oil:2025_12_31"].available_at == \
        datetime(2026, 1, 1, 4, 59, 59, 999999, tzinfo=UTC)


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: printed table rows."""
    return list(EiaWpsrAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
