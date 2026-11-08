"""EIA Short-Term Energy Outlook: Records, Available-at and Gaps from Raw captures made of real EIA
inputs: the archive table is the sample's real capture of outlook.php; the page lines, notice
sentences and workbook cells are copied from EIA's files (each named where it is used)."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_steo.adapter import MONTHS, EiaSteoAdapter
from worldreset.core.models import AdapterRun, Record

REPO = Path(__file__).resolve().parents[2]
OUTLOOK = REPO / "samples" / "eia-steo" / "steo-outlook.html"     # lists 2008..2026 with notices
ARCHIVES = "https://www.eia.gov/outlooks/steo/archives/"
CAPTURED = datetime(2026, 11, 7, tzinfo=UTC)

# The Dates sheet lines: from July 2017 on (jan25_base.xlsx), and the January-June 2017 template
# (mar17_base.xlsx), which has no "Last Historical Month" line.
DATES_2025 = [("Forecast Month -", "January 2025"), ("Last Historical Month--- ", 202412)]
DATES_2017 = [("Forecast Month -", "March 2017"), ("Table Beginning Year--- ", 2013)]

# Rows of jan25_base.xlsx (column A, column B, the 2025 months), under their real table titles.
JAN25 = {
    "1tab": ("Table 1.  U.S. Energy Markets Summary ", [
        (None, "Crude Oil Production (a)", None),
        ("COPRPUS", "(million barrels per day)", [13.45724, 13.26847, 13.5016, 13.53247, 13.54406, 13.54464,
                                                  13.55904, 13.54408, 13.58513, 13.54229, 13.72566, 13.73058]),
    ]),
    "2tab": ("Table 2.  Energy Prices", [
        (None, "Crude Oil (dollars per barrel)", None),
        ("WTIPUUS", "West Texas Intermediate Spot Average", [73, 72, 72, 71, 71, 71, 70, 70, 70, 68, 68, 68]),
        (None, "U.S. Liquid Fuels (dollars per gallon)", None),
        (None, "Retail Prices Including Taxes", None),
        ("MGRARUS_$", "Gasoline Regular Grade (b)", [3.039937, 3.059056, 3.092847, 3.215471, 3.312414, 3.41186,
                                                     3.374355, 3.340004, 3.279854, 3.154024, 3.036931, 2.986181]),
        (None, "(b) Average self-service cash price.", None),
    ]),
    "3atab": ("Table 3a.  World Petroleum and Other Liquid Fuels Production, Consumption, and Inventories", [
        (None, "Production (million barrels per day) (a)", None),
        ("papr_world", "World total", [103.02882169, 103.12878462, 103.30957409, 103.63204228, 103.92524404,
                                       104.43671929, 104.79657755, 104.92647826, 104.91119217, 105.15856079,
                                       105.5995403, 105.33279674]),
    ]),
    "3btab": ("Table 3b.  Non-OPEC Petroleum and Other Liquid Fuels Production  (million barrels per day)", [
        (None, "Petroleum and other liquid fuels production (a)", None),
        ("papr_CA", "Canada", [6.2778935034, 6.3211787261, 6.3007293101, 6.0748350537, 5.9379523985,
                               6.0368993336, 6.2674319649, 6.2760146898, 6.1541931131, 6.3173771274,
                               6.4811065999, 6.5415636528]),
    ]),
    "4atab": ("Table 4a.  U.S. Petroleum and Other Liquid Fuels Supply, Consumption, and Inventories", [
        (None, "Supply (million barrels per day)", None),
        ("COPRPUS", "U.S. total crude oil production (a)", [13.45724, 13.26847, 13.5016, 13.53247, 13.54406,
                                                            13.54464, 13.55904, 13.54408, 13.58513, 13.54229,
                                                            13.72566, 13.73058]),
    ]),
    "7d(2)tab": (("Table 7d part 2.  U.S. Regional Electricity Generation, Electric Power Sector (billion "
                  "kilowatthours), continued from Table 7d part 1"), [
        (None, "Texas (ERCOT)", None),
        ("TOEPGEN_TX", "Total generation", [38.00873, 33.52621, 34.19587, 34.82419, 40.76822, 45.0376,
                                            49.17208, 50.23507, 43.11895, 39.36297, 36.64103, 39.56736]),
    ]),
}
# WTIPUUS in 2024, as the December 2024 and January 2025 issues print it: December is a forecast
# (69) in the first and history (70.12) in the second.
WTI_2024 = {"dec24": [74.15, 77.25, 81.28, 85.35, 80.02, 79.77, 81.8, 76.68, 70.24, 71.99, 69.95, 69],
            "jan25": [74.15, 77.25, 81.28, 85.35, 80.02, 79.77, 81.8, 76.68, 70.24, 71.99, 69.95, 70.12]}
# SNGPRL48 in 2020 in jun24_base.xlsx: the Wayback copy of 2024-06-13 (the first print) and today's
# repost; the June 27 notice names this series.
SHALE_2020 = {"original": [74.78127362, 74.966205846, 75.356197529, 73.473845025, 69.791713879, 70.894442957,
                           72.121557098, 72.851373026, 72.997121809, 72.825426825, 74.888756197, 75.475429167],
              "repost": [71.84193615565128, 72.0444740812714, 72.32314304388788, 70.5304322422559,
                         67.17304547976677, 68.06366849887215, 69.16897937051806, 69.85442782722164,
                         69.99159094768027, 69.7879129672931, 71.85678012656685, 72.48295654066969]}


def _wti(values: list[float]) -> dict[str, tuple[str, list[tuple]]]:
    return {"2tab": ("Table 2.  Energy Prices", [(None, "Crude Oil (dollars per barrel)", None),
                                                 ("WTIPUUS", "West Texas Intermediate Spot Average", values)])}


def _shale(post: str) -> dict[str, tuple[str, list[tuple]]]:
    return {"10btab": ("Table 10b. Crude Oil and Natural Gas Production from Shale and Tight Formations", [
        ("SNGPRL48", "Total U.S. shale dry natural gas production (billion cubic feet per day) (a)",
         SHALE_2020[post])])}


def _workbook(year: int, dates: list[tuple], tables: dict[str, tuple[str, list[tuple]]], saved: str, *,
              months: list[str] = MONTHS) -> bytes:
    """A workbook in the STEO template: the Dates sheet, then each table with its title row, the
    year row (row 3) and the month row (row 4) over one year; docProps says it was ``saved``."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Dates"
    for label, value in dates:
        sheet.append([label, None, None, value])
    for name, (title, rows) in tables.items():
        sheet = book.create_sheet(name)
        sheet.append(["Table of Contents", title])
        sheet.append([None, "U.S. Energy Information Administration  |  Short-Term Energy Outlook"])
        sheet.append(["Forecast date:", None, year, *[None] * 11])
        sheet.append(["Thursday, January 9, 2025", None, *months])
        for code, label, values in rows:
            sheet.append([code, label, *(values or [])])
    buffer = io.BytesIO()
    book.save(buffer)
    # openpyxl stamps its own save time into docProps/core.xml; put EIA's in its place.
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as source, zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            data = source.read(info)
            if info.filename == "docProps/core.xml":
                data = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>" + saved.encode(), data)
            target.writestr(info, data)
    return out.getvalue()


def _notice(released: str, text: str) -> str:
    """A correction notice page, cut to its notice (real markup and sentences)."""
    return (f"<html><body><p>\n <strong>Released:</strong> {released}\n</p>\n<p><strong>Notice:</strong>&nbsp;\n"
            f"{text}\n</p><div>About the Short-Term Energy Outlook</div></body></html>")


# The date lines of EIA's STEO home page in Wayback copies (by timestamp), and the notices' sentences.
PAGES = {
    "20200511191035": "<strong>Release Date:</strong> April 7, 2020\t\t\t&nbsp;|&nbsp;\n"
                      "            <strong>Next Release Date:</strong> May 12, 2020",
    "20200512223310": "<strong>Release Date:</strong> May 12, 2020\t\t\t&nbsp;|&nbsp;\n"
                      "            <strong>Next Release Date:</strong> June 9, 2020",
    "20171115031059": "<strong>Release Date:</strong> November 7, 2017\t\t\t&nbsp;|&nbsp;\n"
                      "            <strong>Next Release Date:</strong> December 12, 2017",
    "20250115195356": "<strong>Release Date:</strong> Jan. 14, 2025\t\t\t&nbsp;|&nbsp;\n"
                      "            <strong>Forecast Completed:</strong> Jan. 9, 2025",
}
NOTICES = {
    "notice_data_01_15_2025.php": _notice("January 15, 2025", (
        "We published incorrect data in Table 3e of the November Short-Term Energy Outlook (STEO) for the "
        "following series: <ul><li>OECD GDP Index (rgdpq_oecd)</li></ul> We reposted the January STEO on "
        "Wednesday, January 15, at 1:00 p.m. with the correct data.")),
    "notice_data_11_14_2024.php": _notice("November 14, 2024", (
        "We published incorrect data in Table 10b of the November Short-Term Energy Outlook (STEO) for the "
        "following series: <ul><li>Total U.S. tight oil production (TOPRL48)</li></ul> We reposted the "
        "November STEO on Thursday, November 14, at 9:00 a.m. with the correct data.")),
    "notice_data_06_27_2024.php": _notice("June 27, 2024", (
        "We published incorrect data in Table 10b of the June Short-Term Energy Outlook (STEO) for the "
        "following series: <ul><li>Total U.S. shale dry natural gas production (SNGPRL48)</li></ul> "
        "We reposted the June STEO on Thursday, June 27, at 1:30 p.m. with the correct data.")),
    "notice_data_08_09_2018.php": _notice("August 9, 2018", (
        "This correction has also been incorporated into the regional consumption totals in STEO Table a1, "
        "Table 3a, and Table 3d.</p><p>EIA corrected the data tables at approximately 5:00 p.m. (Eastern time).")),
    "notice_data_02_08_2023.php": _notice("February 8, 2023", (
        "Our STEO published on February 7 incorrectly noted that U.S. dry natural gas production reached a "
        "record high in January 2023. We updated the text to correct this error, and we reposted the "
        "February STEO the morning of February 8.")),
}


def _raw(raw_root: Path, workbooks: dict[str, bytes], *, pages: tuple[str, ...] = (),
         copies: dict[str, bytes] | None = None, notices: tuple[str, ...] = ()) -> dict[str, Any]:
    """Write the Raw captures (the real archive table, each workbook, the named notices, the named
    page copies, Wayback copies of workbooks by ``<timestamp>/<file>``); return the selection."""
    record_capture(raw_root, "steo-outlook.html", "https://www.eia.gov/outlooks/steo/outlook.php",
                   OUTLOOK.read_bytes(), captured_at=CAPTURED)
    for code, body in workbooks.items():
        record_capture(raw_root, f"{code}_base.xlsx", f"{ARCHIVES}{code}_base.xlsx", body, captured_at=CAPTURED)
    for name in notices:
        record_capture(raw_root, name, f"{ARCHIVES}{name}", NOTICES[name].encode(), captured_at=CAPTURED)
    for stamp in pages:
        page = f"<html><body><h1>Short-Term Energy Outlook</h1>\n<p>\n            {PAGES[stamp]}\n</p></body></html>"
        record_capture(raw_root, f"wayback/{stamp}/steo.html",
                       f"https://web.archive.org/web/{stamp}id_/https://www.eia.gov/outlooks/steo/",
                       page.encode(), captured_at=CAPTURED)
    for name, body in (copies or {}).items():
        stamp, file = name.split("/")
        record_capture(raw_root, f"wayback/{name}", f"https://web.archive.org/web/{stamp}id_/{ARCHIVES}{file}",
                       body, captured_at=CAPTURED)
    return {"issues": list(workbooks), "outlook": "steo-outlook.html",
            "pages": [f"wayback/{stamp}/steo.html" for stamp in pages],
            "copies": [f"wayback/{name}" for name in copies or {}]}


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return EiaSteoAdapter(raw_root, selection).run(run_id="test")


def _by_id(run: AdapterRun) -> dict[str, Record]:
    return {record.record_id: record for record in run.records}


@pytest.mark.parametrize(("code", "pages", "opens", "reference"), [
    # The archive table lists May 2020 as 05/11; EIA's page said "Release Date: May 12, 2020".
    ("may20", ("20200512223310",), "2020-05-12T16:15:00+00:00",
     "20200512223310id_/https://www.eia.gov/outlooks/steo/#release_date=2020-05-12"),
    # A copy from the afternoon of May 11 still shows April's issue: it dates April, not May. With
    # no copy dating May, the later of the table's day and the schedule rule's (Tuesday May 12).
    ("may20", ("20200511191035",), "2020-05-12T16:15:00+00:00",
     "https://www.eia.gov/outlooks/steo/release_schedule.php#schedule_day=2020-05-12"),
    # The table lists November 2017 as 11/14, a week after the page's day (the workbook was saved
    # 2017-11-06): the page wins; EST.
    ("nov17", ("20171115031059",), "2017-11-07T17:15:00+00:00",
     "20171115031059id_/https://www.eia.gov/outlooks/steo/#release_date=2017-11-07"),
    # The page and the table agree ("Jan." abbreviated on the page from 2021).
    ("jan25", ("20250115195356",), "2025-01-14T17:15:00+00:00",
     "20250115195356id_/https://www.eia.gov/outlooks/steo/#release_date=2025-01-14"),
    # No copy, and the table's day is the later one.
    ("jan25", (), "2025-01-14T17:15:00+00:00", "https://www.eia.gov/outlooks/steo/outlook.php#release_date=2025-01-14"),
])
def test_an_issue_opens_at_12_15_on_the_release_day_its_page_states(
        tmp_path: Path, code: str, pages: tuple[str, ...], opens: str, reference: str) -> None:
    year = 2000 + int(code[3:])
    notices = ("notice_data_01_15_2025.php",) if code == "jan25" else ()
    workbook = _workbook(year, DATES_2025, _wti([70.0] * 12), f"{year}-01-01T00:00:00Z")    # saved before release
    run = _run(tmp_path, _raw(tmp_path, {code: workbook}, pages=pages, notices=notices))
    assert {(record.available_at.isoformat(), record.availability.precision) for record in run.records} == {
        (opens, "exact")}
    assert {record.availability.reference.removeprefix("https://web.archive.org/web/")
            for record in run.records} == {reference}
    assert not run.gaps


@pytest.mark.parametrize(("code", "saved", "notice", "copies", "posts", "gaps"), [
    # jan25: noticed (Table 3e) but the workbook was saved 2025-01-08, before the 01-14 release,
    # and holds no rgdpq/forex series: the bytes EIA released. No Gap.
    ("jan25", "2025-01-08T22:00:29Z", "notice_data_01_15_2025.php", {},
     [("2025-01", "2025-01-14T17:15:00+00:00", "exact", "original")], []),
    # nov24: saved 2024-11-13 16:20 EST, after the 12:15 release; reposted "at 9:00 a.m." on 11-14.
    ("nov24", "2024-11-13T21:20:55Z", "notice_data_11_14_2024.php", {},
     [("2024-11+repost", "2024-11-14T14:00:00+00:00", "exact", "repost")],
     ["original_before_repost_not_captured"]),
    # aug18: "EIA corrected the data tables at approximately 5:00 p.m. (Eastern time)", EDT.
    ("aug18", "2018-08-09T16:17:59Z", "notice_data_08_09_2018.php", {},
     [("2018-08+repost", "2018-08-09T21:00:00+00:00", "exact", "repost")],
     ["original_before_repost_not_captured"]),
    # feb23's real notice gives no time ("the morning of February 8"), here with a workbook saved
    # after the release (the real one was saved before it): the end of the notice's day.
    ("feb23", "2023-02-08T13:00:00Z", "notice_data_02_08_2023.php", {},
     [("2023-02+repost", "2023-02-09T04:59:59.999999+00:00", "day", "repost")],
     ["original_before_repost_not_captured"]),
    # jun24: the Wayback copy of 2024-06-13, saved 2024-06-07 before the 06-11 release, is the
    # first print; today's file, saved 06-27, the repost "at 1:30 p.m.". Two Vintages, no Gap.
    ("jun24", "2024-06-27T15:45:22Z", "notice_data_06_27_2024.php",
     {"20240613190415/jun24_base.xlsx": "2024-06-07T18:41:57Z"},
     [("2024-06", "2024-06-11T16:15:00+00:00", "exact", "original"),
      ("2024-06+repost", "2024-06-27T17:30:00+00:00", "exact", "repost")], []),
    # A Wayback copy taken after the repost holds the repost: no first print, still the Gap.
    ("jun24", "2024-06-27T15:45:22Z", "notice_data_06_27_2024.php",
     {"20241002000000/jun24_base.xlsx": "2024-06-27T15:45:22Z"},
     [("2024-06+repost", "2024-06-27T17:30:00+00:00", "exact", "repost")],
     ["original_before_repost_not_captured"]),
])
def test_a_noticed_issue_is_a_repost_only_when_its_workbook_was_saved_after_the_release(
        tmp_path: Path, code: str, saved: str, notice: str, copies: dict[str, str],
        posts: list[tuple[str, str, str, str]], gaps: list[str]) -> None:
    if code == "jun24":                     # table 10b's 2020 columns, as first printed and as reposted
        workbook = _workbook(2020, DATES_2025, _shale("repost"), saved)
        copies = {name: _workbook(2020, DATES_2025, _shale("original"), copy_saved)
                  for name, copy_saved in copies.items()}
    else:
        workbook = _workbook(2000 + int(code[3:]), DATES_2025, _wti([70.0] * 12), saved)
    run = _run(tmp_path, _raw(tmp_path, {code: workbook}, notices=(notice,), copies=copies))
    assert sorted({(record.vintage_key, record.available_at.isoformat(), record.availability.precision,
                    record.payload["post"]) for record in run.records}) == posts
    assert [gap.reason for gap in run.gaps] == gaps
    assert run.manifest.extras["reposted_issues"] == ([] if code == "jan25" else [code])


def test_the_first_print_and_the_repost_are_two_vintages_of_each_value(tmp_path: Path) -> None:
    records = _by_id(_run(tmp_path, write_sample(tmp_path)))
    first = records["eia-steo:SNGPRL48:2020-01:2024-06"]
    repost = records["eia-steo:SNGPRL48:2020-01:2024-06+repost"]
    assert (first.payload["value"], repost.payload["value"]) == ("74.78127362", "71.84193615565128")
    assert (first.payload["post"], repost.payload["post"]) == ("original", "repost")
    assert first.payload["issue_month"] == repost.payload["issue_month"] == "2024-06"
    assert first.logical_key == repost.logical_key and first.native_order < repost.native_order < "2024-07"


@pytest.mark.parametrize(("series", "name", "unit", "table"), [
    ("WTIPUUS", "West Texas Intermediate Spot Average", "dollars per barrel", "2tab"),
    # "(b)" is a footnote; the unit is the heading two lines up.
    ("MGRARUS_$", "Gasoline Regular Grade (b)", "dollars per gallon", "2tab"),
    # Table 1 prints the unit as the label, under a heading naming the series; table 4a prints the
    # series too (twice in the real file): one Record, both tables.
    ("COPRPUS", "Crude Oil Production (a)", "million barrels per day", "1tab 4atab"),
    # Lower- and mixed-case codes of tables 3a-3e are series too, kept as printed.
    ("papr_world", "World total", "million barrels per day", "3atab"),
    ("papr_CA", "Canada", "million barrels per day", "3btab"),
    # "Texas (ERCOT)" names a region; the unit is the table title's.
    ("TOEPGEN_TX", "Total generation", "billion kilowatthours", "7d(2)tab"),
])
def test_each_series_is_one_record_a_month_with_the_unit_its_heading_states(
        tmp_path: Path, series: str, name: str, unit: str, table: str) -> None:
    tables = dict(JAN25)
    tables["4atab"] = (JAN25["4atab"][0], [*JAN25["4atab"][1], JAN25["4atab"][1][1]])
    # A code with no number, only the "-" EIA prints for no data, is counted, never a Record.
    tables["2tab"] = (JAN25["2tab"][0], [*JAN25["2tab"][1], ("PRRCAUS", "Propane Residential", ["-"] * 12)])
    workbook = _workbook(2025, DATES_2025, tables, "2025-01-08T22:00:29Z")
    run = _run(tmp_path, _raw(tmp_path, {"jan25": workbook}, notices=("notice_data_01_15_2025.php",)))
    record = _by_id(run)[f"eia-steo:{series}:2025-06:2025-01"]
    assert record.logical_key == f"{series}:2025-06"
    assert (record.payload["series"], record.payload["name"], record.payload["unit"], record.payload["table"]) == (
        series, name, unit, table)
    assert len([other for other in run.records if other.payload["series"] == series]) == 12
    assert run.manifest.counts.duplicate_copies == 24          # COPRPUS printed 3 times, 12 months each
    assert run.manifest.extras["rows_without_values"] == 1


@pytest.mark.parametrize(("code", "dates", "year", "value_through", "kind_from"), [
    # From July 2017 the Dates sheet states it: "Last Historical Month--- 202405".
    ("jun24", [("Forecast Month -", "June 2024"), ("Last Historical Month--- ", 202405)], 2024, "2024-05", None),
    # January-June 2017: only "Forecast Month - March 2017"; history through February.
    ("mar17", DATES_2017, 2017, "2017-02", "forecast_month"),
    ("jan17", [("Forecast Month -", "January 2017")], 2016, "2016-12", "forecast_month"),
])
def test_history_ends_at_the_last_historical_month_or_before_the_forecast_month(
        tmp_path: Path, code: str, dates: list[tuple], year: int, value_through: str, kind_from: str | None) -> None:
    # WTIPUUS as mar17_base.xlsx prints it for 2017 (the label indented, as in the 2017 template).
    wti = {"2tab": ("Table 2.  Energy Prices", [
        (None, "Crude Oil (dollars per barrel)", None),
        ("WTIPUUS", "   West Texas Intermediate Spot Average", [52.5, 53.44, 53, 53, 53, 53, 54, 54, 54, 54, 54, 54])])}
    notices = ("notice_data_06_27_2024.php",) if code == "jun24" else ()
    workbook = _workbook(year, dates, wti, f"{year - 1}-01-01T00:00:00Z")      # saved before release
    run = _run(tmp_path, _raw(tmp_path, {code: workbook}, notices=notices))
    months = [f"{year}-{number:02d}" for number in range(1, 13)]
    assert [(record.payload["observed_month"], record.payload["kind"]) for record in run.records] == [
        (month, "value" if month <= value_through else "forecast") for month in months]
    assert {record.provenance.get("kind_from") for record in run.records} == {kind_from}
    assert {record.payload["name"] for record in run.records} == {"West Texas Intermediate Spot Average"}


def test_a_revision_between_issues_is_a_new_vintage_of_the_series_month(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    records = _by_id(run)
    first, revised = records["eia-steo:WTIPUUS:2024-12:2024-12"], records["eia-steo:WTIPUUS:2024-12:2025-01"]
    assert (first.payload["value"], first.payload["kind"]) == ("69", "forecast")
    assert (revised.payload["value"], revised.payload["kind"]) == ("70.12", "value")
    assert first.available_at == datetime(2024, 12, 10, 17, 15, tzinfo=UTC)
    assert revised.available_at == datetime(2025, 1, 14, 17, 15, tzinfo=UTC)
    assert first.logical_key == revised.logical_key and first.native_order < revised.native_order
    assert not run.gaps


def test_a_missing_file_an_unlisted_issue_and_an_off_template_sheet_are_gaps(tmp_path: Path) -> None:
    # nov24 has a Dates sheet with neither line; dec24's month row starts with a quarter; may20 is
    # listed but not captured; dec37 is not listed.
    selection = _raw(tmp_path, {
        "nov24": _workbook(2024, [("Table Beginning Year--- ", 2020)], _wti([70.0] * 12), "2024-01-01T00:00:00Z"),
        "dec24": _workbook(2024, DATES_2025, _wti([70.0] * 12), "2024-01-01T00:00:00Z",
                           months=["Quarter", *MONTHS[1:]]),
    }, notices=("notice_data_11_14_2024.php",))
    run = _run(tmp_path, selection | {"issues": ["nov24", "dec24", "may20", "dec37"]})
    assert not run.records
    assert sorted((gap.locator, gap.reason.split(":")[0]) for gap in run.gaps) == [
        ("dec24_base.xlsx#2tab", "layout_unrecognised"), ("dec37", "issue_not_listed"),
        ("may20_base.xlsx", "capture_unavailable"), ("nov24_base.xlsx", "no_last_historical_month")]


def write_sample(raw_root: Path) -> dict[str, Any]:
    """December 2024 and January 2025 (2024's WTI, December revised from forecast to history),
    January dated by a Wayback copy of EIA's page and noticed without a repost; and June 2024,
    whose first print (a Wayback copy) and repost are two Vintages."""
    return _raw(raw_root, {
        "dec24": _workbook(2024, [("Last Historical Month--- ", 202411)], _wti(WTI_2024["dec24"]),
                           "2024-12-05T20:43:18Z"),
        "jan25": _workbook(2024, DATES_2025, _wti(WTI_2024["jan25"]), "2025-01-08T22:00:29Z"),
        "jun24": _workbook(2020, [("Last Historical Month--- ", 202405)], _shale("repost"), "2024-06-27T15:45:22Z"),
    }, pages=("20250115195356",),
        copies={"20240613190415/jun24_base.xlsx": _workbook(2020, [("Last Historical Month--- ", 202405)],
                                                            _shale("original"), "2024-06-07T18:41:57Z")},
        notices=("notice_data_01_15_2025.php", "notice_data_06_27_2024.php"))


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: monthly values of three issues, one reposted."""
    return list(_run(tmp_path, write_sample(tmp_path)).records)
