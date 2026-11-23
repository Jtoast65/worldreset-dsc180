"""EIA Weekly Petroleum Status Report: Records, Available-at and Gaps from small Raw captures.

Most inputs are trimmed real files: lines of EIA's issue pages and CSV tables (value columns cut
to the first few) and rows of the schedule page's copies on the Wayback Machine, whitespace
between tags removed.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any

import httpx
import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_wpsr.acquire import acquire
from worldreset.adapters.eia_wpsr.adapter import EiaWpsrAdapter
from worldreset.adapters.wayback import CDX, LISTING_FIELDS
from worldreset.core.models import AdapterRun, Record

CAPTURED = datetime(2026, 10, 28, tzinfo=UTC)
BASE = "https://www.eia.gov/petroleum/supply/weekly/archive"
SCHEDULE_URL = "https://www.eia.gov/petroleum/supply/weekly/schedule.php"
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
}
TABLE9 = ('"STUB_1","STUB_2","12/26/25","12/19/25","12/27/24","12/29/23"\n'
          '"Crude Oil Production ","Domestic Production","13,814","13,834","13,493","13,200"\n'
          '"Crude Oil Production ","Alaska","420","425","444","439"\n')


def _capture(raw_root: Path, filename: str, url: str, body: str | bytes,
             final_url: str | None = None) -> None:
    record_capture(raw_root, filename, url, body if isinstance(body, bytes) else body.encode(),
                   captured_at=CAPTURED, final_url=final_url)


def _table(raw_root: Path, folder: str, table: str, body: str) -> None:
    _capture(raw_root, f"{folder}/table{table.lower()}.csv",
             f"{BASE}/{folder[:4]}/{folder}/csv/table{table.lower()}.csv", body)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The Monday 17:00 exception issue, the regular Wednesday issue after it (whose prior-week
    column reprints the first's week) and its table 9, which has two stub columns."""
    _capture(raw_root, "schedule/live-20261028/schedule.php", SCHEDULE_URL, SCHEDULE)
    for folder, body in TABLE1.items():
        _table(raw_root, folder, "1", body)
    _table(raw_root, "2025_12_31", "9", TABLE9)
    return {"issues": ["2025_12_29", "2025_12_31"], "tables": ["1", "9"],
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
    # The first print of week 12-19 and the next issue's prior-week column.
    assert (first.payload["week_ending"], first.payload["current"]) == ("2025-12-19", "838.353")
    assert (later.payload["prior_week"], later.payload["prior"]) == ("2025-12-19", "838.400")
    assert first.logical_key == later.logical_key and first.native_order < later.native_order
    assert later.payload["header"][:3] == ["12/26/25", "12/19/25", "Difference"]
    assert later.payload["values"][4] == "819.000" and later.payload["table"] == "1"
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


# Schedule copies: the 2017 copy, and three copies that disagree about 2025 (the Archive serves
# the 2024-12-16 copy from its 2024-12-17 capture).
STANDARD_2017 = ("The standard release time and day of the week will be at 10:30 a.m. (Eastern time) on "
                 "Wednesdays with the following exceptions. All times are Eastern.")
STANDARD = ("<p>The standard release time and day of the week will be at 10:30 a.m. eastern time on "
            "Wednesdays with the following exceptions. All times are eastern.</p>")
JAN_23 = ('<tr class="past-holiday"><th scope="row">January 17, 2025</th><td>January 23, 2025</td>'
          "<td>Thursday</td><td>12:00 p.m.</td><td>Martin Luther King Jr. Day / Inauguration</td></tr>")
COPIES = {   # listed timestamp: (the capture the Archive serves instead, or None; the copy)
    "20170430081104": (None, (
        f"<h3>Holiday Release Schedule</h3>\n\n{STANDARD_2017}\n\n<br /><br />\n\n<table>"
        '<tr class="pastholiday">\n<td>February 17, 2017</td>\n<td>February 23, 2017</td>\n'
        "<td>Thursday</td>\n<td>11:00 a.m.</td>\n<td>President's</td>\n</tr></table>")),
    "20241216220036": ("20241217175517", (
        '<p>The standard release time and day of the week will be at 10:30 a.m. (Eastern time) '
        "on Wednesdays with the following exceptions. All times are Eastern.</p><table>"
        '<tr><th scope="row">January 17, 2025</th><td>January 23, 2025</td><td>Thursday</td>'
        "<td>11:00 a.m.</td><td>Martin Luther King Jr. / Inauguration</td></tr></table>")),
    "20251228152631": (None, (
        f"{STANDARD}<table>{JAN_23}"
        '<tr><th scope="row">December 19, 2025</th><td class="message-updated">December 29, 2025'
        "</td><td>Monday</td><td>10:30 a.m.</td><td>Christmas</td></tr></table>")),
    "20260118223951": (None, (
        f"{STANDARD}<table>{JAN_23}"
        '<tr class="past-holiday"><th scope="row">December 19, 2025</th>'
        '<td class="message-updated">December 29, 2025</td><td>Monday</td><td>5:00 p.m.</td>'
        "<td>Christmas</td></tr></table>")),
}


def _copy_url(stamp: str) -> str:
    return f"https://web.archive.org/web/{stamp}id_/{SCHEDULE_URL}"


def _copies(raw_root: Path, stamps: list[str]) -> list[str]:
    """Save the copies as acquire.py does (``wayback/<listed timestamp>/schedule.php``, the URL
    the Archive served it from in the sidecar) and return their filenames, oldest first."""
    for stamp in stamps:
        served, body = COPIES[stamp]
        _capture(raw_root, f"wayback/{stamp}/schedule.php", _copy_url(stamp), body,
                 final_url=_copy_url(served) if served else None)
    return [f"wayback/{stamp}/schedule.php" for stamp in stamps]


def _issue_run(raw_root: Path, folder: str, tables: dict[str, str], schedules: list[str]) -> AdapterRun:
    for table, body in tables.items():
        _table(raw_root, folder, table, body)
    return EiaWpsrAdapter(raw_root, {"issues": [folder], "tables": list(tables),
                                     "schedules": schedules}).run(run_id="t")


@pytest.mark.parametrize(("folder", "page", "table1", "copy", "issue_date", "opens"), ids=[
    "page-typo-2026", "page-typo-2017", "off-schedule-2022"], argvalues=[
    # The page's "Release Date" is a typo (a Sunday before the week ended); the folder and the
    # archive listing say 2026-06-24, a Wednesday.
    ("2026_06_24",
     ("<p>\n          Data for week ending June 19, 2026&nbsp;&nbsp;\n          |&nbsp;&nbsp;<strong>Release "
      "Date:</strong>&nbsp; June 14, 2026&nbsp;&nbsp;\n          |&nbsp;&nbsp;"),
     '"STUB_1","6/19/26","6/12/26","Difference"\n"Crude Oil","743.325","758.473","-15.148"\n',
     "20260118223951", "2026-06-24", datetime(2026, 6, 24, 14, 30, tzinfo=UTC)),
    # The page says March 1; the issue (week ending 2/17) came out on Thursday 2017-02-23 at 11:00.
    ("2017_02_23",
     ("<p>\nData for week ending February 23, 2017 \n&nbsp;&nbsp;|&nbsp;&nbsp; \n<strong>Release Date:"
      "</strong>&nbsp;\nMarch 1, 2017  \n&nbsp;&nbsp;|&nbsp;&nbsp;"),
     '"STUB_1","2/17/17","2/10/17","Difference"\n"Crude Oil","1,213.761","1,213.197","0.564"\n',
     "20170430081104", "2017-02-23", datetime(2017, 2, 23, 16, 0, tzinfo=UTC)),
    # An off-schedule issue: only its page says when it came out, at no scheduled time.
    ("2022_06_17_data",
     ("<p>\nData for week ending June 17, 2022&nbsp;&nbsp;|&nbsp;&nbsp; \n<strong>Release Date:</strong>"
      "&nbsp;\nJune 29, 2022 \n&nbsp;&nbsp;|&nbsp;&nbsp;"),
     '"STUB_1","6/17/22","6/10/22","Difference"\n"Crude Oil","923.146","930.326","-7.180"\n',
     "20170430081104", "2022-06-29", datetime(2022, 6, 30, 3, 59, 59, 999999, tzinfo=UTC)),
])
def test_release_day(tmp_path: Path, folder: str, page: str, table1: str, copy: str,
                     issue_date: str, opens: datetime) -> None:
    _capture(tmp_path, f"{folder}/wpsr_{folder}.php", f"{BASE}/{folder[:4]}/{folder}/wpsr_{folder}.php", page)
    run = _issue_run(tmp_path, folder, {"1": table1}, _copies(tmp_path, [copy]))
    record = _by_id(run.records)[f"eia-wpsr:table1:Crude Oil:{folder}"]
    assert (record.payload["issue_date"], record.available_at) == (issue_date, opens)
    assert record.native_order.startswith(issue_date)


def test_an_off_schedule_issue_without_its_page_is_a_gap(tmp_path: Path) -> None:
    run = _issue_run(tmp_path, "2023_11_03_data", {"1": TABLE1["2025_12_29"]}, [])
    assert run.records == ()
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("2023_11_03_data/wpsr_2023_11_03_data.php", "release_day_unknown:FileNotFoundError")]


def test_the_newest_schedule_copy_listing_a_day_wins(tmp_path: Path) -> None:
    """EIA corrected its table: the 2024-12 copy lists Thursday 2025-01-23 at 11:00 a.m., later
    copies at 12:00 p.m.; the 2025-12-28 copy lists Monday 2025-12-29 at 10:30 a.m., the
    2026-01-18 copy at 5:00 p.m. No live page: an acquire run after EIA trims its table has none."""
    schedules = _copies(tmp_path, ["20241216220036", "20251228152631", "20260118223951"])
    _table(tmp_path, "2025_01_23", "1",
           '"STUB_1","1/17/25","1/10/25","Difference"\n"Crude Oil","806.229","806.997","-0.768"\n')
    _table(tmp_path, "2025_12_29", "1",   # this issue's table 1 is unquoted, one decimal, padded
           "STUB_1,12/19/2025,12/12/2025,Difference,Percent Change,12/20/2024,Difference,Percent Change,,,,,\r\n"
           "Crude Oil,837.8,836.6,1.2,0.1,810.1,27.7,3.4,,,,,\r\n")
    _table(tmp_path, "2025_12_31", "1",
           '"STUB_1","12/26/25","12/19/25","Difference"\n"Crude Oil","836.107","837.793","-1.686"\n')
    folders = ["2025_01_23", "2025_12_29", "2025_12_31"]
    run = EiaWpsrAdapter(tmp_path, {"issues": folders, "tables": ["1"], "schedules": schedules}).run(run_id="t")
    records = _by_id(run.records)
    thursday, monday, wednesday = (records[f"eia-wpsr:table1:Crude Oil:{folder}"] for folder in folders)
    assert thursday.available_at == datetime(2025, 1, 23, 17, 0, tzinfo=UTC)
    assert monday.available_at == datetime(2025, 12, 29, 22, 0, tzinfo=UTC)
    assert monday.availability.reference == f"{_copy_url('20260118223951')}#alternate_release=2025-12-29T17:00"
    # The standard rule is cited from the newest copy stating it on or before the release day.
    assert wednesday.available_at == datetime(2025, 12, 31, 15, 30, tzinfo=UTC)
    assert wednesday.availability.reference.startswith(f"{_copy_url('20251228152631')}#standard=Wednesday-10:30;")


@pytest.mark.parametrize(("table", "body", "lines"), ids=[
    "regions", "two-stubs", "cushing", "indent-with-year", "indent", "repeat"], argvalues=[
    # A region row breaks down the row printed before it, PADD sub-districts included.
    ("6", ('"STUB_1","6/6/25","5/30/25","Difference"\n'
           '"Distillate Fuel Oil","108.884","107.638","1.246"\n'
           '"East Coast (PADD 1)","25.547","24.126","1.421"\n'
           '"New England (PADD 1A)","3.055","2.952","0.103"\n'
           '"15 ppm sulfur and Under","99.513","98.616","0.897"\n'
           '"East Coast (PADD 1)","24.139","22.834","1.305"\n'),
     ["Distillate Fuel Oil", "Distillate Fuel Oil | East Coast (PADD 1)",
      "Distillate Fuel Oil | New England (PADD 1A)", "15 ppm sulfur and Under",
      "15 ppm sulfur and Under | East Coast (PADD 1)"]),
    # Two stub columns: the first stays in front.
    ("2", ('"STUB_1","STUB_2","6/6/25","5/30/25","Difference"\n'
           '"Refiner Inputs and Utilization ","Crude Oil Inputs","17,226","16,998","228"\n'
           '"Refiner Inputs and Utilization ","East Coast (PADD 1)","774","841","-67"\n'
           '"Refiner Inputs and Utilization ","Gross Inputs","17,364","17,192","172"\n'
           '"Refiner Inputs and Utilization ","East Coast (PADD 1)","776","844","-67"\n'),
     ["Refiner Inputs and Utilization | Crude Oil Inputs",
      "Refiner Inputs and Utilization | Crude Oil Inputs | East Coast (PADD 1)",
      "Refiner Inputs and Utilization | Gross Inputs",
      "Refiner Inputs and Utilization | Gross Inputs | East Coast (PADD 1)"]),
    # Cushing, listed between the PADDs, is a region too.
    ("4", ('"STUB_1","12/26/25","12/19/25","Difference"\n'
           '"Commercial (Excluding SPR)","422.888","424.822","-1.934"\n'
           '"Midwest (PADD 2)","105.197","104.349","0.848"\n'
           '"Cushing","22.112","21.569","0.543"\n'
           '"Gulf Coast (PADD 3)","238.177","241.062","-2.885"\n'),
     ["Commercial (Excluding SPR)", "Commercial (Excluding SPR) | Midwest (PADD 2)",
      "Commercial (Excluding SPR) | Cushing", "Commercial (Excluding SPR) | Gulf Coast (PADD 3)"]),
    # Indented labels hang under the label above; the monthly block's year stays in front.
    ("11", ('"STUB_1","STUB_2","STUB_3","STUB_4","Jan","Feb","Mar"\n'
            '"2024","Crude Oil","  WTI - Cushing","","74.15","77.25","81.28"\n'
            '"2024","Motor Gasoline","  Conventional","    New York Harbor","2.244","2.326","2.480"\n'
            '"2024","  RBOB Regular","    Los Angeles","","2.274","2.555","2.911"\n'),
     ["2024 | Crude Oil | WTI - Cushing", "2024 | Motor Gasoline | Conventional | New York Harbor",
      "2024 | Motor Gasoline | RBOB Regular | Los Angeles"]),
    ("14", ('"STUB_1","3/24","3/31","4/7"\n'
            '"Motor Gasoline","3.240","3.288","3.370"\n'
            '"  Regular","3.115","3.162","3.243"\n'
            '"    East Coast (PADD 1)","2.961","2.992","3.079"\n'
            '"      New England (PADD 1A)","2.933","2.944","2.967"\n'),
     ["Motor Gasoline", "Motor Gasoline | Regular", "Motor Gasoline | Regular | East Coast (PADD 1)",
      "Motor Gasoline | Regular | East Coast (PADD 1) | New England (PADD 1A)"]),
    # The CSV prints "Blended with Ethanol" under Reformulated, then under Conventional, without
    # the nesting: the repeat keeps its occurrence number.
    ("3", ('"STUB_1","STUB_2","6/6/25","5/30/25","Difference"\n'
           '"Refiner Net Production ","Reformulated","93","99","-6"\n'
           '"Refiner Net Production ","Blended with Ethanol","93","99","-6"\n'
           '"Refiner Net Production ","Conventional","1,133","1,043","90"\n'
           '"Refiner Net Production ","Blended with Ethanol","438","412","26"\n'),
     ["Refiner Net Production | Reformulated", "Refiner Net Production | Blended with Ethanol",
      "Refiner Net Production | Conventional", "Refiner Net Production | Blended with Ethanol#2"]),
])
def test_line_names_the_row_it_breaks_down(tmp_path: Path, table: str, body: str, lines: list[str]) -> None:
    run = _issue_run(tmp_path, "2025_06_11", {table: body}, [])
    assert [record.logical_key for record in run.records] == [f"table{table}:{line}" for line in lines]
    assert run.gaps == ()


def test_tables_are_named_as_the_issue_prints_them(tmp_path: Path) -> None:
    """Table 5A is read (from ``table5a.csv``); table 10, discontinued, is not asked for."""
    _table(tmp_path, "2025_06_11", "5A",
           '"STUB_1","STUB_2","6/6/25","5/30/25","Difference"\n'
           '"Motor Gasoline ","Total Motor Gasoline","229.804","228.300","1.504"\n'
           '"Motor Gasoline ","East Coast (PADD 1)","59.469","58.584","0.884"\n'
           '"Motor Gasoline ","New England (PADD 1A)","4.059","3.779","0.279"\n')
    run = EiaWpsrAdapter(tmp_path, {"issues": ["2025_06_11"]}).run(run_id="t")
    record = _by_id(run.records)["eia-wpsr:table5A:Motor Gasoline | Total Motor Gasoline | "
                                 "New England (PADD 1A):2025_06_11"]
    assert (record.payload["table"], record.payload["current"]) == ("5A", "4.059")
    missing = {gap.locator.removeprefix("2025_06_11/") for gap in run.gaps}
    assert "table5a.csv" not in missing and "table10.csv" not in missing and len(missing) == 13
    with pytest.raises(ValueError, match="unknown WPSR tables"):
        EiaWpsrAdapter(tmp_path, {"issues": ["2025_06_11"], "tables": ["10"]})


def test_a_row_that_does_not_fit_its_header_is_a_gap(tmp_path: Path) -> None:
    """A row one cell short of its block's header would read its cells under the wrong columns."""
    run = _issue_run(tmp_path, "2025_06_11", {"1": (
        '"STUB_1","6/6/25","5/30/25","Difference","Percent Change"\n'
        '"Crude Oil","834.474","837.881","-3.407","-0.400"\n'
        '"Commercial (Excluding SPR)","432.415","437.059","-3.644"\n')}, [])
    assert [record.logical_key for record in run.records] == ["table1:Crude Oil"]
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("2025_06_11/table1.csv#row=3", "row_does_not_fit_header")]
    assert run.raw_only_rows == 1


@pytest.mark.usefixtures("archive_clock")
def test_a_wayback_copy_the_archive_will_not_serve_is_a_gap(tmp_path: Path, monkeypatch) -> None:
    """acquire.py keeps a listed copy it could not fetch in ``schedules``; the Adapter records a
    Gap for it instead of silently reading one copy fewer."""
    def answer(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith(CDX):
            return httpx.Response(200, text=json.dumps([
                LISTING_FIELDS, ["20251228152631", SCHEDULE_URL, "A" * 32, "200", "9000"],
                ["20260118223951", SCHEDULE_URL, "B" * 32, "200", "9000"]]))
        if url == _copy_url("20251228152631"):
            return httpx.Response(200, text=COPIES["20251228152631"][1])
        if url == SCHEDULE_URL:
            return httpx.Response(200, text=SCHEDULE)
        if url == f"{BASE}/2025/2025_12_29/csv/table1.csv":
            return httpx.Response(200, text=TABLE1["2025_12_29"])
        return httpx.Response(404)

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client",
                        lambda **options: client(transport=httpx.MockTransport(answer), **options))
    monkeypatch.setattr(httpx, "get", lambda url, **options: httpx.Client().get(url, **options))
    selection = acquire(tmp_path, {"issues": ["2025_12_29"], "tables": ["1"], "wayback": True})
    assert selection["schedules"][1:] == ["wayback/20251228152631/schedule.php",
                                          "wayback/20260118223951/schedule.php"]
    run = EiaWpsrAdapter(tmp_path, selection).run(run_id="t")
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("wayback/20260118223951/schedule.php", "schedule_unavailable:FileNotFoundError")]
    assert len(run.records) == 1


@pytest.mark.parametrize("row", [
    "<tr><td>January 17, 2025</td><td>January 23, 2025</td><td>Thursday</td><td>12:00 p.m.</td></tr>",
    "<tr><td>Jan. 17, 2025</td><td>Jan 23, 2025</td><td>Thursday</td><td>12:00 p.m.</td></tr>",
    "<tr><td>Sept. 12, 2025</td><td>Sept. 18, 2025</td><td>Thursday</td><td>12:00 p.m.</td></tr>",
])
def test_a_schedule_row_reads_written_out_and_abbreviated_months(row: str) -> None:
    from worldreset.adapters._eia.wpsr import schedule_exceptions
    assert list(schedule_exceptions(f"<table>{row}</table>").values()) == [time(12, 0)]


def test_without_a_schedule_copy_a_release_is_gated_at_the_end_of_its_day(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["schedules"] = []
    records = _by_id(EiaWpsrAdapter(tmp_path, selection).run(run_id="t").records)
    assert records["eia-wpsr:table1:Crude Oil:2025_12_31"].available_at == \
        datetime(2026, 1, 1, 4, 59, 59, 999999, tzinfo=UTC)


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: printed table rows."""
    return list(EiaWpsrAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
