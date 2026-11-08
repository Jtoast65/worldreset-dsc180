"""EIA-930 daily electricity demand: Records, Available-at and Gaps from small Raw captures, built
from real cells of EIA's workbooks, reference tables, file list and pages."""

from __future__ import annotations

import io
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import openpyxl
import pytest

from worldreset.adapters._eia import wayback
from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_electricity_930_daily.acquire import (
    FILE_LIST_URL,
    REFERENCE_URL,
    SIX_MONTH_URL,
    WORKBOOK_URL,
    acquire,
    filtered_six_month,
    filtered_workbook,
)
from worldreset.adapters.eia_electricity_930_daily.adapter import (
    ABOUT_COPY,
    ABOUT_COPY_FILE,
    ABOUT_FILE,
    ABOUT_URL,
    GUIDE_COPY,
    GUIDE_FILE,
    GUIDE_URL,
    NEW_GUIDE_COPY,
    NEW_GUIDE_FILE,
    NEW_GUIDE_URL,
    REFERENCE_FILE,
    EiaElectricity930DailyAdapter,
)
from worldreset.core.models import AdapterRun, Record

CAPTURED = datetime(2026, 10, 28, tzinfo=UTC)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
BA_HOURLY = ["BA", "UTC time", "Local date", "Hour", "Local time", "Time zone", "Demand forecast",
             "Demand", "Net generation", "Imputed demand", "Adjusted demand"]
REGION_HOURLY = ["Region", "UTC time", "Local date", "Hour", "Local time", "Time zone",
                 "Demand forecast", "Demand"]
DAILY = ["{first}", "Local date", "Time zone", "Demand forecast", "Demand"]
BALANCE = ('"Balancing Authority","Data Date","Hour Number","Local Time at End of Hour",'
           '"UTC Time at End of Hour","Demand (MW)"\n'
           "AVA,03/07/2025,1,03/07/2025 1:00:00 AM,03/07/2025 9:00:00 AM,1300\n"
           "CISO,03/07/2025,1,03/07/2025 1:00:00 AM,03/07/2025 9:00:00 AM,21000\n"
           "AVA,03/12/2025,1,03/12/2025 1:00:00 AM,03/12/2025 8:00:00 AM,1250\n")
# The real header lines of the other two six-month families.
INTERCHANGE = ('"Balancing Authority","Data Date","Hour Number","Directly Interconnected Balancing '
               'Authority","Interchange (MW)","Local Time at End of Hour","UTC Time at End of Hour",'
               '"Region","DIBA_Region"\n')
SUBREGION = ('"Balancing Authority","Data Date","Hour Number","Sub-Region","Demand (MW)",'
             '"Local Time at End of Hour","UTC Time at End of Hour"\n')
# Real rows of EIA930_Reference_Tables.xlsx (2026-11-06).
BA_TABLE = [
    ("BA Code", "BA Name", "Time Zone", "Region/Country Code", "Region/Country Name", "Generation Only BA",
     "Demand by BA Subregion", "U.S. BA", "Active BA", "Activation Date", "Retirement Date"),
    ("AVA", "Avista Corporation", "Pacific", "NW", "Northwest", "No", "No", "Yes", "Yes", "", ""),
    ("BHBA", "Black Hills Energy", "Mountain", "NW", "Northwest", "No", "Yes", "Yes", "Yes", "4/1/2026", ""),
    ("CISO", "California Independent System Operator", "Pacific", "CAL", "California", "No", "Yes", "Yes",
     "Yes", "", ""),
    ("LGEE", "Louisville Gas and Electric Company and Kentucky Utilities Company", "Eastern", "MIDW",
     "Midwest", "No", "No", "Yes", "Yes", "", ""),
    ("OVEC", "Ohio Valley Electric Corporation", "Eastern", "MIDA", "Mid-Atlantic", "No", "No", "Yes", "No",
     "", "12/1/2018"),
    ("TPWR", "City of Tacoma, Department of Public Utilities, Light Division", "Pacific", "NW", "Northwest",
     "No", "No", "Yes", "Yes", "", ""),
]
REGION_TABLE = [("Region/Country Code", "Region/Country Name", "Time Zone"),
                ("US48", "United States Lower 48", "Eastern"), ("CAN", "Canada", "")]
# The sentences the time rules cite, as the About page (today, and its 2021 copy) and the 2016 user
# guide print them.
ABOUT = (b"Daily data for each data element are generally available at the same time as hourly data "
         b"for that data element, with the exception that yesterday's daily demand data are typically "
         b"available by 10:00 a.m. eastern time today.")
ABOUT_2021 = ("with the exception that yesterday’s daily demand data is typically available by "
              "10:00 a.m. Eastern Time today.").encode()
GUIDE = (b"Data Temporarily Withheld: The current data availability discussed above does not apply to "
         b"ten BAs for which data is withheld for two days.")
# The start of eia.gov's answer (HTTP 200, text/html) for a workbook it does not have.
ERROR_PAGE = b'<!doctype html>\n<html lang="en">\n<head>\n'
# Real lines of EIA930_File_List_Meta.csv: no SUBREGION file before 2018 Jul_Dec.
FILE_LIST = """\
"#SURVEY","FILENAME","CONTENT_FILENAME","DESCRIPTION","YEAR","PERIOD","MONTHS","LAST_UPDATED","LAST_REVISED"
EIA-930 OC,EIA930_BALANCE_2017_Jul_Dec.csv,EIA930_BALANCE_2017_Jul_Dec.csv,BALANCE,2017,2,Jul_Dec,11/06/2026 10:42:09.000000,11/06/2026 10:42:09.000
EIA-930 OC,EIA930_INTERCHANGE_2017_Jul_Dec.csv,EIA930_INTERCHANGE_2017_Jul_Dec.csv,INTERCHANGE,2017,2,Jul_Dec,11/06/2026 10:42:09.000000,11/06/2026 10:42:09.000
EIA-930 OC,EIA930_BALANCE_2018_Jan_Jun.csv,EIA930_BALANCE_2018_Jan_Jun.csv,BALANCE,2018,1,Jan_Jun,11/06/2026 10:42:13.000000,11/06/2026 10:42:13.000
EIA-930 OC,EIA930_INTERCHANGE_2018_Jan_Jun.csv,EIA930_INTERCHANGE_2018_Jan_Jun.csv,INTERCHANGE,2018,1,Jan_Jun,11/06/2026 10:42:13.000000,11/06/2026 10:42:13.000
EIA-930 OC,EIA930_BALANCE_2018_Jul_Dec.csv,EIA930_BALANCE_2018_Jul_Dec.csv,BALANCE,2018,2,Jul_Dec,11/06/2026 10:42:19.000000,11/06/2026 10:42:19.000
EIA-930 OC,EIA930_INTERCHANGE_2018_Jul_Dec.csv,EIA930_INTERCHANGE_2018_Jul_Dec.csv,INTERCHANGE,2018,2,Jul_Dec,11/06/2026 10:42:19.000000,11/06/2026 10:42:19.000
EIA-930 OC,EIA930_SUBREGION_2018_Jul_Dec.csv,EIA930_SUBREGION_2018_Jul_Dec.csv,SUBREGION,2018,2,Jul_Dec,11/06/2026 10:42:19.000000,11/06/2026 10:42:19.000
EIA-930 OC,EIA930_BALANCE_2019_Jan_Jun.csv,EIA930_BALANCE_2019_Jan_Jun.csv,BALANCE,2019,1,Jan_Jun,11/06/2026 10:42:25.000000,11/06/2026 10:42:25.000
"""
# The replacement guide's first lines (Wayback 20190102045237): no "Data Temporarily Withheld".
NEW_GUIDE = b"U.S. Electric System Operating Data: User Guide and Known Issues, January 11, 2018"
GUIDE_EVIDENCE = (f"https://web.archive.org/web/{GUIDE_COPY}/{GUIDE_URL}#data_temporarily_withheld;"
                  "gate=two_days_later_10:00_eastern")
ABOUT_EVIDENCE = f"{ABOUT_URL}#yesterdays_daily_demand_by_10:00_eastern"


def _workbook(first: str, hourly_header: list[str], hourly: list[list[Any]], daily: list[list[Any]]) -> bytes:
    book = openpyxl.Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("Published Hourly Data")
    sheet.append(hourly_header)
    for row in hourly:
        sheet.append([first, *row])
    sheet = book.create_sheet("Published Daily Data")
    sheet.append([name.format(first="BA" if first != "US48" else "Region") for name in DAILY])
    for row in daily:
        sheet.append([first, *row])
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def _reference_tables() -> bytes:
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, rows in (("BAs", BA_TABLE), ("Regions", REGION_TABLE)):
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(list(row))
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def _hour(utc: datetime, day: date, *values: Any) -> list[Any]:
    naive = utc.replace(tzinfo=None)                 # a workbook's cells carry no zone
    return [naive, datetime.combine(day, datetime.min.time()), 1, naive, "Pacific", None, *values]


def _capture(raw_root: Path, filename: str, url: str, body: bytes) -> None:
    record_capture(raw_root, filename, url, body, captured_at=CAPTURED)


def _write_workbook(raw_root: Path, name: str, body: bytes) -> None:
    _capture(raw_root, f"gridmonitor/{name}.xlsx", WORKBOOK_URL.format(name=name), body)


def _write_reference_and_evidence(raw_root: Path, *, guide: bool = False) -> None:
    _capture(raw_root, REFERENCE_FILE, REFERENCE_URL, _reference_tables())
    _capture(raw_root, ABOUT_FILE, ABOUT_URL, ABOUT)
    _capture(raw_root, ABOUT_COPY_FILE, wayback.copy_url(ABOUT_COPY, ABOUT_URL), ABOUT_2021)
    if guide:
        _capture(raw_root, GUIDE_FILE, wayback.copy_url(GUIDE_COPY, GUIDE_URL), GUIDE)
        _capture(raw_root, NEW_GUIDE_FILE, wayback.copy_url(NEW_GUIDE_COPY, NEW_GUIDE_URL), NEW_GUIDE)


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return EiaElectricity930DailyAdapter(raw_root, selection).run(run_id="test")


def write_sample(raw_root: Path) -> dict[str, Any]:
    """US48 (a region sheet: no imputed or adjusted columns) and Avista (AVA) for 2025-03-07..09,
    the spring clock change; AVA has an imputed hour, and no demand on 2025-03-08."""
    d7, d8, d9 = date(2025, 3, 7), date(2025, 3, 8), date(2025, 3, 9)
    _write_reference_and_evidence(raw_root)
    _write_workbook(raw_root, "Region_US48", _workbook(
        "US48", REGION_HOURLY,
        [_hour(datetime(2025, 3, 7, 23, tzinfo=UTC), d7, 455000), _hour(datetime(2025, 3, 8, 0, tzinfo=UTC), d7, 461000),
         _hour(datetime(2025, 3, 9, 23, tzinfo=UTC), d9, 430500)],
        [[d7, "Eastern", None, 10800000], [d8, "Eastern", None, 10500000], [d9, "Eastern", None, 10250000]]))
    _write_workbook(raw_root, "AVA", _workbook(
        "AVA", BA_HOURLY,
        [_hour(datetime(2025, 3, 7, 9, tzinfo=UTC), d7, 1300, 400, None, 1300),
         _hour(datetime(2025, 3, 8, 2, tzinfo=UTC), d7, None, 400, 1420, 1420),     # imputed: the peak
         _hour(datetime(2025, 3, 8, 3, tzinfo=UTC), d7, 9999, 400, 1350, 1350)],    # anomalous, replaced
        [[d7, "Pacific", None, 30500], [d8, "Pacific", None, None]]))               # 2025-03-09 absent
    _capture(raw_root, "sixmonth/EIA930_BALANCE_2025_Jan_Jun.csv",
             SIX_MONTH_URL.format(name="EIA930_BALANCE_2025_Jan_Jun.csv"), BALANCE.encode())
    return {"respondents": ["Region_US48", "AVA"], "start_day": "2025-03-07", "end_day": "2025-03-09",
            "six_month": ["sixmonth/EIA930_BALANCE_2025_Jan_Jun.csv"]}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    records = _by_key(run.records)
    # The next day at 10:00 New York: EST before the clock change, EDT from 2025-03-09 on.
    assert records["US48:2025-03-07"].available_at == datetime(2025, 3, 8, 15, 0, tzinfo=UTC)
    assert records["US48:2025-03-08"].available_at == datetime(2025, 3, 9, 14, 0, tzinfo=UTC)
    assert records["US48:2025-03-09"].availability.precision == "exact"
    assert records["US48:2025-03-09"].availability.reference == f"{ABOUT_EVIDENCE};local_date=2025-03-09"
    us = records["US48:2025-03-07"].payload
    assert us == {"respondent": "US48", "local_date": "2025-03-07", "time_zone": "Eastern",
                  "demand_mwh": "10800000", "peak_mw": "461000",
                  "peak_hour_ending_utc": "2025-03-08T00:00:00Z", "hours": 2,
                  "imputed_hours": None, "adjusted_hours": None, "flag": "revised_not_first_print"}
    # A balancing authority: the peak is EIA's adjusted value, and replaced hours are counted.
    ava = records["AVA:2025-03-07"].payload
    assert (ava["demand_mwh"], ava["peak_mw"], ava["peak_hour_ending_utc"]) == ("30500", "1420",
                                                                               "2025-03-08T02:00:00Z")
    assert (ava["imputed_hours"], ava["adjusted_hours"]) == (2, 2)
    # No demand published is a raw-only row, a day not in the workbook a Gap; neither is a Record.
    assert sorted(gap.reason for gap in run.gaps) == ["day_not_in_workbook", "no_demand_published"]
    assert len(run.records) == 4
    # The evidence the time rules rest on is listed with the data; the guide only when it is needed.
    read = {capture.locator for capture in run.raw_captures}
    assert {REFERENCE_FILE, ABOUT_FILE, ABOUT_COPY_FILE} <= read and GUIDE_FILE not in read


@pytest.mark.parametrize(("name", "day", "demand", "available_at", "evidence"), [
    # TPWR's real daily totals: EIA withheld it two days through 2018-02-04, then the next day.
    ("TPWR", date(2017, 3, 1), 16007, datetime(2017, 3, 3, 15, tzinfo=UTC), GUIDE_EVIDENCE),
    ("TPWR", date(2018, 2, 4), 12505, datetime(2018, 2, 6, 15, tzinfo=UTC), GUIDE_EVIDENCE),
    ("TPWR", date(2018, 2, 5), 13960, datetime(2018, 2, 6, 15, tzinfo=UTC), ABOUT_EVIDENCE),
    ("AVA", date(2017, 3, 1), 39550, datetime(2017, 3, 2, 15, tzinfo=UTC), ABOUT_EVIDENCE),
], ids=["TPWR-2017-03-01", "TPWR-2018-02-04", "TPWR-2018-02-05", "AVA-2017-03-01"])
def test_withheld_authorities_open_two_days_later_through_2018_02_04(
        tmp_path: Path, name: str, day: date, demand: int, available_at: datetime, evidence: str) -> None:
    _write_reference_and_evidence(tmp_path, guide=True)
    _write_workbook(tmp_path, name, _workbook(name, BA_HOURLY, [], [[day, "Pacific", None, demand]]))
    run = _run(tmp_path, {"respondents": [name], "start_day": day.isoformat(), "end_day": day.isoformat()})
    (record,) = run.records
    assert record.available_at == available_at
    assert record.availability.reference == f"{evidence};local_date={day.isoformat()}"


def test_a_withheld_days_gap_holds_the_frontier_before_its_own_release(tmp_path: Path) -> None:
    """AVA's 2017-03-02 and TPWR's 2017-03-01 open together on 03-03 at 10:00; TPWR's 03-02, missing
    here, would have opened on 03-04, so the run holds everything through 03-03 10:00."""
    _write_reference_and_evidence(tmp_path, guide=True)
    _write_workbook(tmp_path, "TPWR", _workbook("TPWR", BA_HOURLY, [], [[date(2017, 3, 1), "Pacific", None, 16007]]))
    _write_workbook(tmp_path, "AVA", _workbook("AVA", BA_HOURLY, [], [[date(2017, 3, 1), "Pacific", None, 39550],
                                                                      [date(2017, 3, 2), "Pacific", None, 38115]]))
    run = _run(tmp_path, {"respondents": ["AVA", "TPWR"], "start_day": "2017-03-01", "end_day": "2017-03-02"})
    assert [gap.locator for gap in run.gaps] == ["gridmonitor/TPWR.xlsx#TPWR:2017-03-02"]
    assert run.complete_coverage_frontier == datetime(2017, 3, 3, 15, tzinfo=UTC)
    assert {GUIDE_FILE, NEW_GUIDE_FILE} <= {capture.locator for capture in run.raw_captures}


@pytest.mark.parametrize(("name", "zone", "days", "daily", "records", "gaps"), [
    # OVEC retired 2018-12-01: its daily sheet ends 2018-11-30, and later days are not asked for.
    ("OVEC", "Eastern", ("2018-11-29", "2018-12-02"), [(date(2018, 11, 29), 1294), (date(2018, 11, 30), 1166)],
     ["OVEC:2018-11-29", "OVEC:2018-11-30"], []),
    # BHBA was activated 2026-04-01: the day before is not asked for.
    ("BHBA", "Mountain", ("2026-03-31", "2026-04-02"), [(date(2026, 4, 1), 20746), (date(2026, 4, 2), 20623)],
     ["BHBA:2026-04-01", "BHBA:2026-04-02"], []),
    # A hole inside a life stays: BHBA lists 2026-04-09 with no demand, and 2026-04-10 is not listed.
    ("BHBA", "Mountain", ("2026-04-09", "2026-04-10"), [(date(2026, 4, 9), None)],
     [], ["no_demand_published", "day_not_in_workbook"]),
])
def test_days_outside_an_authoritys_life_are_not_asked_for(
        tmp_path: Path, name: str, zone: str, days: tuple[str, str], daily: list[tuple[date, int | None]],
        records: list[str], gaps: list[str]) -> None:
    _write_reference_and_evidence(tmp_path)
    _write_workbook(tmp_path, name, _workbook(name, BA_HOURLY, [], [[day, zone, None, demand] for day, demand in daily]))
    run = _run(tmp_path, {"respondents": [name], "start_day": days[0], "end_day": days[1]})
    assert [record.logical_key for record in run.records] == records
    assert [gap.reason for gap in run.gaps] == gaps
    assert (run.complete_coverage_frontier is not None) == (not gaps)


# LGEE's real hourly adjusted demand from the hour ending at the given UTC time on. Its hourly sheet
# dates hours on a fixed UTC-5 all year, but its daily total covers the New York day.
@pytest.mark.parametrize(("day", "total", "first_end", "demand", "expected"), [
    # EDT: the day's first hour (ending 01:00 EDT, 05:00Z) is dated the day before in the hourly
    # sheet, and it is the day's peak.
    (date(2018, 9, 22), 84060, datetime(2018, 9, 22, 5, tzinfo=UTC),
     [3959, 3674, 3463, 3290, 3244, 3151, 3249, 3290, 3401, 3572, 3656, 3708, 3697, 3684, 3652, 3616, 3566,
      3597, 3530, 3572, 3596, 3459, 3295, 3139, 2981],
     ("84060", "3959", "2018-09-22T05:00:00Z", 24)),
    # The fall clock change: the New York day has 25 hours.
    (date(2018, 11, 4), 80264, datetime(2018, 11, 4, 5, tzinfo=UTC),
     [3081, 2978, 2931, 2918, 2944, 2964, 3033, 3172, 3277, 3421, 3421, 3331, 3282, 3197, 3165, 3143, 3175,
      3288, 3418, 3555, 3503, 3458, 3344, 3199, 3066],
     ("80264", "3555", "2018-11-05T00:00:00Z", 25)),
])
def test_hours_follow_the_day_the_daily_total_covers(
        tmp_path: Path, day: date, total: int, first_end: datetime, demand: list[int],
        expected: tuple[str, str, str, int]) -> None:
    hourly = []
    for n, value in enumerate(demand):
        end = first_end + timedelta(hours=n)
        hourly.append(_hour(end, (end - timedelta(hours=6)).date(), value, None, None, value))
    _write_reference_and_evidence(tmp_path)
    _write_workbook(tmp_path, "LGEE", _workbook("LGEE", BA_HOURLY, hourly, [[day, "Eastern", None, total]]))
    run = _run(tmp_path, {"respondents": ["LGEE"], "start_day": day.isoformat(), "end_day": day.isoformat()})
    payload = run.records[0].payload
    assert (payload["demand_mwh"], payload["peak_mw"], payload["peak_hour_ending_utc"], payload["hours"]) == expected


@pytest.mark.parametrize(("filename", "body", "reason"), [
    ("gridmonitor/CISO.xlsx", None, "capture_unavailable:FileNotFoundError"),
    # eia.gov's HTML page for a workbook it does not have, saved as if it were one.
    ("gridmonitor/Region_CAN.xlsx", ERROR_PAGE, "capture_unavailable:BadZipFile"),
    ("sixmonth/EIA930_SUBREGION_2025_Jan_Jun.csv", b'"Balancing Authority","Data Date"\n',
     "six_month_file_unusable:ValueError"),
])
def test_unusable_captures_are_gaps(tmp_path: Path, filename: str, body: bytes | None, reason: str) -> None:
    selection = write_sample(tmp_path)
    if filename.startswith("gridmonitor/"):
        selection["respondents"].append(Path(filename).stem)
    else:
        selection["six_month"].append(filename)
    if body is not None:
        _capture(tmp_path, filename, "https://www.eia.gov/electricity/gridmonitor/", body)
    assert reason in [gap.reason for gap in _run(tmp_path, selection).gaps]


def test_acquire_refuses_error_pages_and_takes_six_month_files_from_eias_list(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """eia.gov answers a workbook it does not have (Region_CAN, listed in EIA's Regions table) with
    HTTP 200 and an HTML page: acquire stops rather than capture it or drop the respondent. The
    six-month files are those EIA lists (SUBREGION from 2018 Jul_Dec). A filtered copy cut for
    another window is refused, not reused."""
    ava = _workbook("AVA", BA_HOURLY, [], [[date(2018, 6, 30), "Pacific", None, 25263],
                                           [date(2018, 7, 1), "Pacific", None, 25242]])
    six_month = {"BALANCE": BALANCE, "INTERCHANGE": INTERCHANGE, "SUBREGION": SUBREGION}
    served = {REFERENCE_URL: (XLSX, _reference_tables()), ABOUT_URL: ("text/html", ABOUT),
              wayback.copy_url(ABOUT_COPY, ABOUT_URL): ("text/html", ABOUT_2021),
              WORKBOOK_URL.format(name="AVA"): (XLSX, ava),
              WORKBOOK_URL.format(name="Region_CAN"): ("text/html; charset=UTF-8", ERROR_PAGE),
              FILE_LIST_URL: ("application/octet-stream", FILE_LIST.encode())}
    for line in FILE_LIST.splitlines()[1:]:
        name, family = line.split(",")[1], line.split(",")[3]
        served[SIX_MONTH_URL.format(name=name)] = ("application/octet-stream", six_month[family].encode())

    def eia(request: httpx.Request) -> httpx.Response:
        content_type, body = served[str(request.url)]
        return httpx.Response(200, headers={"content-type": content_type}, content=body)

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **options: client(transport=httpx.MockTransport(eia), **options))
    monkeypatch.setattr(wayback, "PAUSE_SECONDS", 0.0)
    selection = {"respondents": ["AVA"], "start_day": "2018-06-30", "end_day": "2018-07-01", "filter": True}
    with pytest.raises(ValueError, match="Region_CAN.xlsx with an HTML page"):
        acquire(tmp_path / "can", {**selection, "respondents": ["AVA", "Region_CAN"]})
    chosen = acquire(tmp_path, selection)
    assert chosen["six_month"] == [f"sixmonth/EIA930_{name}.csv" for name in (
        "BALANCE_2018_Jan_Jun", "INTERCHANGE_2018_Jan_Jun", "BALANCE_2018_Jul_Dec", "INTERCHANGE_2018_Jul_Dec",
        "SUBREGION_2018_Jul_Dec")]
    assert not (tmp_path / "can/gridmonitor/Region_CAN.xlsx").exists()
    run = _run(tmp_path, chosen)
    assert [record.logical_key for record in run.records] == ["AVA:2018-06-30", "AVA:2018-07-01"]
    assert not run.gaps
    with pytest.raises(FileExistsError, match="local_dates=2018-06-30..2018-07-01"):
        acquire(tmp_path, {**selection, "end_day": "2018-07-02"})


def test_filtered_copies_keep_only_the_window(tmp_path: Path) -> None:
    write_sample(tmp_path)
    body = (tmp_path / "gridmonitor/Region_US48.xlsx").read_bytes()
    book = openpyxl.load_workbook(io.BytesIO(filtered_workbook(body, date(2025, 3, 8), date(2025, 3, 8))))
    assert book.sheetnames == ["Published Hourly Data", "Published Daily Data"]
    # The daily sheet keeps the window; the hourly sheet a day more on each side.
    assert book["Published Daily Data"].max_row == 2 and book["Published Hourly Data"].max_row == 4
    kept = filtered_six_month(BALANCE.encode(), "BALANCE", {"AVA"}, date(2025, 3, 7), date(2025, 3, 11))
    assert kept.decode().count("\n") == 2 and "CISO" not in kept.decode()


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: daily demand per respondent."""
    return list(_run(tmp_path, write_sample(tmp_path)).records)
