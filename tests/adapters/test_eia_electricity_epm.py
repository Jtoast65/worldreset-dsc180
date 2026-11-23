"""EIA Electric Power Monthly tables: the real sample (samples/eia-electricity-epm), and small real
snippets for the rest: page lines from Wayback copies of the EPM page, cells of real tables, the
dates of real ZIP members."""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from datetime import UTC, date, datetime
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_electricity_epm import acquire
from worldreset.adapters.eia_electricity_epm.acquire import (
    _filtered_zip,
    dating_copies,
    issue_names,
)
from worldreset.adapters.eia_electricity_epm.adapter import (
    EiaElectricityEpmAdapter,
    page_release,
    read_table,
)
from worldreset.core.models import Record

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "eia-electricity-epm"
CAPTURED = datetime(2026, 11, 8, tzinfo=UTC)
PAGE_URL = "https://www.eia.gov/electricity/monthly/"

# The release lines of real copies of the EPM page, one per layout (Wayback timestamp).
PAGE_2017 = ("<p><strong>Data for April 2017</strong>&nbsp;&nbsp;|&nbsp;&nbsp;<strong>Release Date:&nbsp;</strong>"
             "June 23, 2017&nbsp;&nbsp;|&nbsp;&nbsp;<strong>Next Release:</strong> July 25, 2017&nbsp;<br>\n\t  |"
             "&nbsp;&nbsp;<a href=\"pdf/epm.pdf\" class=\"pdf\">full report</a>&nbsp;&nbsp;|&nbsp;&nbsp;<b>Re-release "
             "date:</b> June 29, 2017 &nbsp;&nbsp;|&nbsp;&nbsp;<a href=\"revision_notice.php\">Revision</a></p>")  # 20170630101144
PAGE_2019 = ("<p><strong>Data for December 2018</strong>&nbsp;&nbsp;|&nbsp;&nbsp;<strong>Release date:&nbsp;</strong>"
             "February 27, 2019&nbsp;&nbsp;|&nbsp;&nbsp;<strong>Next release: </strong>March 26, 2019&nbsp;<br>")  # 20190228073719
PAGE_2022_MAY = ("<span class=\"responsive-container\">Data for March 2022</span>\t\t\t<span class=\"responsive-container\">"
                 "\n\t\t\t\t<span class=\"label\">Release Date:</span> <span class=\"date\">May 24, 2022</span>\n\t\t\t"
                 "</span>\n\t\t\t<span class=\"responsive-container\">\n\t\t\t\t<span class=\"label\">Next Release Date:"
                 "</span> <span class=\"date\">Delayed</span>")                                      # 20220630093308
PAGE_2022_JULY = ("<span class=\"responsive-container\">Data for April 2022</span>\t\t\t<span class=\"responsive-container\">"
                  "\n\t\t\t\t<span class=\"label\">Release Date:</span> <span class=\"date\">July 6, 2022</span>\n\t\t\t"
                  "</span>\n\t\t\t<span class=\"responsive-container\">\n\t\t\t\t<span class=\"label\">Next Release Date:"
                  "</span> <span class=\"date\">July 26, 2022</span>")                               # 20220708220543
PAGE_2024 = ("<span class=\"responsive-container\">Data for June 2024</span>\t\t\t<span class=\"responsive-container\">"
             "\n\t\t\t\t<span class=\"label\">Release Date:</span> <span class=\"date\">\n\t\t\t\t\tAugust 23, 2024"
             "\t\t\t\t</span>")                                                                       # 20240830162801
PAGE_2026 = ("<span class=\"responsive-container\">Data for March 2026</span>\t\t\t<span class=\"responsive-container\">"
             "\n\t\t\t\t<span class=\"label\">Release Date:</span> <span class=\"date\">\n\t\t\t\t\tMay 21, 2026\t\t\t\t"
             "</span>\n\t\t\t</span>\n\t\t\t<span class=\"responsive-container\">\n\t\t\t\t<span class=\"label\">Next "
             "Release Date:</span> <span class=\"date\">\n\t\t\t\t\tJune 24, 2026\t\t\t\t</span>")   # 20260531021439
# The first entry of EIA's revision-notice page (includes/revision-notice.php, read 2026-11-06).
NOTICE = ("<h3>Revision/Correction</h3>\n\t\t<p><em>Electric Power Monthly</em> May 2026 Revision Notice</p>\n\t\t"
          "<p>June 3, 2026</p>\n\t\t<p>EIA has revised Table 5.6A, Average Price of Electricity to Ultimate Customers "
          "by End-Use Sector, by State, and Table 5.6B, ..., to correct March 2026 residential price values for Maryland.")

# Real table cells: the title and header rows, merges and a few rows of each table named.
UNITS = ["Year", "Month", "Entity ID", "Entity Name", "Plant Producer Type", "Plant Name", "Plant State", "Plant ID",
         "Generator ID", "Net Summer Capacity (MW)", "Technology", "Energy Source Code", "Prime Mover Code"]
MAY2026_5_6_A = ([["Table 5.6.A. Average Price of Electricity to Ultimate Customers by End-Use Sector,"],
                  ["by State, March 2026 and 2025 (Cents per Kilowatthour)"],
                  ["", "Residential", None, "Commercial", None, "Industrial", None, "Transportation", None,
                   "All Sectors", None],
                  ["Census Division\nand State", *["March 2026", "March 2025"] * 5],
                  ["Maryland", 22.2, 18.94, 16.54, 13.83, 14.76, 13.32, 14.86, 11.92, 19.06, 16.14]],
                 ["B3:C3", "D3:E3", "F3:G3", "H3:I3", "J3:K3"])
MAY2026_6_4 = ([["Table 6.4. Retired Utility Scale Generating Units by Operating Company, Plant, and Month, 2026"], UNITS,
                [2026, 1, 13048, "City of Mountain Lake - (MN)", "Electric Utility", "Mountain Lake", "MN", 1998, "2",
                 0.9, "Natural Gas Internal Combustion Engine", "NG", "IC"]], [])
AUGUST2024_6_5 = ([["Table 6.5. Planned U.S. Electric Generating Unit Additions"],
                   [*UNITS, "Status", "Nameplate Capacity (MW)"],
                   [2024, 7, 63830, "7V Solar Ranch, LLC", "IPP", "7V Solar Ranch", "TX", 64239, "7V1", 240,
                    "Solar Photovoltaic", "SUN", "PV", "(V) Under construction, more than 50 percent complete", 240]], [])
JUNE2022_5_3 = ([["Table 5.3. Average Price of Electricity to Ultimate Customers:"],
                 ["Total by End-Use Sector, 2012 - April 2022 (Cents per Kilowatthour)"],
                 ["Period", "Residential", "Commercial", "Industrial", "Transportation", "All Sectors"],
                 ["Annual Totals"], [2012, 11.88, 10.09, 6.67, 10.21, 9.84]], ["A4:F4"])


def _book(rows: list[list[Any]], merges: list[str]) -> bytes:
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    for merged in merges:
        book.active.merge_cells(merged)
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def _zip(members: dict[str, tuple[bytes, tuple[int, ...]]]) -> bytes:
    """A ZIP whose members carry the given dates (the dates of the real members)."""
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, (body, written) in members.items():
            archive.writestr(zipfile.ZipInfo(name, written), body)
    return stream.getvalue()


def _capture(raw_root: Path, filename: str, body: bytes | str, url: str) -> str:
    record_capture(raw_root, filename, url, body.encode() if isinstance(body, str) else body, captured_at=CAPTURED)
    return filename


def _issue(raw_root: Path, name: str, members: dict[str, tuple[tuple[list[list[Any]], list[str]], tuple[int, ...]]],
           uploaded: str | None = "") -> None:
    """An issue's ZIP and its ``Last-Modified`` capture: ``uploaded`` (an HTTP date), by default
    noon UTC of the day its last member was written, or none at all."""
    url = f"{PAGE_URL}archive/{name}.zip"
    _capture(raw_root, f"{name}.zip", _zip({member: (_book(*table), written) for member, (table, written) in members.items()}),
             url)
    if uploaded == "":
        uploaded = format_datetime(datetime(*max(written for _, written in members.values())[:3], 12, tzinfo=UTC),
                                   usegmt=True)
    if uploaded is not None:
        _capture(raw_root, f"{name}.zip.last-modified", uploaded, url)


def _page(raw_root: Path, stamp: str, html: str) -> str:
    return _capture(raw_root, f"wayback/{stamp}/monthly.html", html, f"https://web.archive.org/web/{stamp}id_/{PAGE_URL}")


def _end_of_day_ny(day: str) -> datetime:
    """The end of a New York day (EDT, all of this file's days) in UTC."""
    return datetime.fromisoformat(f"{day}T23:59:59.999999-04:00").astimezone(UTC)


def _by_id(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.record_id: record for record in records}


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample (samples/eia-electricity-epm); its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the real sample: table cells, listed units, tombstones."""
    return list(EiaElectricityEpmAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def _sample_run():
    return EiaElectricityEpmAdapter(SAMPLE, json.loads((SAMPLE / "selection.json").read_text())).run(run_id="sample")


def test_the_sample_dates_each_issue_from_a_page_copy_and_keys_each_value_once() -> None:
    run = _sample_run()
    records = _by_id(run.records)
    assert not run.gaps
    assert run.extras["records_by_table"] == {"5.3": 465, "5.6.A": 1240, "6.1": 1140, "6.6": 1059}
    # A Wayback copy of 2026-09-30 dates the September issue (data for July 2026): its first
    # print of July opens at the end of 2026-09-24 New York; the October issue revises it.
    first = records["eia-electricity-epm:5.3:Year 2026 | July:Residential:2026-09"]
    assert first.available_at == _end_of_day_ny("2026-09-24") and first.payload["value"] == "18.31"
    assert first.availability.reference == \
        f"https://web.archive.org/web/20260930000340id_/{PAGE_URL}#release_date=2026-09-24"
    revised = records["eia-electricity-epm:5.3:Year 2026 | July:Residential:2026-10"]
    assert revised.logical_key == first.logical_key and revised.available_at == _end_of_day_ny("2026-10-23")
    # "Sept" rows are September.
    assert records["eia-electricity-epm:5.3:Year 2025 | Sept:Residential:2026-10"].payload["observed_month"] == "2025-09"
    # Windows relative to the data month name their months: year-to-date rows of each issue are
    # their own quantities, not revisions of each other, and so are 6.1's rolling columns.
    for issue, month in (("2026-09", "July"), ("2026-10", "August")):
        ytd = records[f"eia-electricity-epm:5.3:Year to Date through {month} | 2025:Residential:{issue}"]
        assert ytd.payload["observed_month"] == f"2025-{'07' if month == 'July' else '08'}"
    wind = "eia-electricity-epm:6.1:Onshore Wind (Summer Capacity) | Utility Scale Facilities:"
    assert records[f"{wind}Net Change in Capacity - Current Month and Prior Periods / Current Month (August 2026):2026-10"
                   ].payload["observed_month"] == "2026-08"
    outlook = f"{wind}Changes in and Total Net Summer Capacity -- Outlook Based on Reports to EIA / Planned Net Change"
    assert records[f"{outlook} / Next 12 Months (September 2026 to August 2027):2026-10"
                   ].payload["observed_month"] == "2027-08"
    # 6.1 prints "All Other" twice: the second keeps its own key, with a suffix no label uses.
    assert f"eia-electricity-epm:6.1:All Other | Utility Scale Facilities:{'As of End of August 2026'} / " \
           "Total In-Service Capacity~2:2026-10" in records
    # A planned retirement keeps one key while its month moves (August -> November 2026); one the
    # October issue no longer lists gets a tombstone when that issue opens.
    moved = [records[f"eia-electricity-epm:6.6:3161:3:{issue}"] for issue in ("2026-09", "2026-10")]
    assert [record.payload["observed_month"] for record in moved] == ["2026-08", "2026-11"]
    gone = records["eia-electricity-epm:6.6:55027:951:deleted:2026-10"]
    assert gone.payload_kind == "tombstone" and gone.logical_key == "6.6:55027:951"
    assert gone.available_at == _end_of_day_ny("2026-10-23") and gone.payload == {"issue_month": "2026-10"}
    assert sum(record.payload_kind == "tombstone" for record in run.records) == 13


@pytest.mark.parametrize(("html", "stated"), [
    (PAGE_2017, ("2017-04", date(2017, 6, 23))),          # the re-release line is not the release line
    (PAGE_2019, ("2018-12", date(2019, 2, 27))),          # "Release date:", 2019-2020
    (PAGE_2022_JULY, ("2022-04", date(2022, 7, 6))),
    (PAGE_2026, ("2026-03", date(2026, 5, 21))),
    ("<p>Next Release Date: November 24, 2026</p>", None),
], ids=["2017", "2019", "2022", "2026", "next-release-only"])
def test_page_release_reads_each_layout_of_the_epm_page(html: str, stated: tuple[str, date] | None) -> None:
    assert page_release(html) == stated


@pytest.mark.parametrize(("pages", "opens"), [
    # EIA released june2022 on 2022-07-06; a July copy naming April 2022 dates it.
    ([("20220630093308", PAGE_2022_MAY), ("20220708220543", PAGE_2022_JULY)], "2022-07-06"),
    # A copy naming another data month dates nothing here: no Records, a Gap.
    ([("20220630093308", PAGE_2022_MAY)], None),
], ids=["late-issue", "no-copy"])
def test_an_issue_is_dated_by_the_copy_naming_its_data_month(tmp_path: Path, pages: list[tuple[str, str]],
                                                             opens: str | None) -> None:
    _issue(tmp_path, "june2022", {"Table_5_03.xlsx": (JUNE2022_5_3, (2022, 7, 1, 11, 47, 42))})
    selection = {"issues": ["june2022"], "pages": [_page(tmp_path, stamp, html) for stamp, html in pages]}
    run = EiaElectricityEpmAdapter(tmp_path, selection).run(run_id="t")
    if opens is None:
        assert not run.records and [gap.reason for gap in run.gaps] == ["release_day_unknown"]
        return
    assert {record.available_at for record in run.records} == {_end_of_day_ny(opens)}
    assert {record.payload["data_month"] for record in run.records} == {"2022-04"}


@pytest.mark.parametrize(("name", "page", "members", "uploaded", "expect", "gaps"), [
    # may2026: released 2026-05-21; EIA rewrote 5.6.A on 2026-06-02, the ZIP went up on 06-03
    # 13:54 GMT and the notice is dated 06-03. 5.6.A opens at the notice and its first print is a
    # Gap; 6.4 was not re-issued.
    ("may2026", PAGE_2026,
     {"Table_5_06_A.xlsx": (MAY2026_5_6_A, (2026, 6, 2, 13, 8, 34)), "Table_6_04.xlsx": (MAY2026_6_4, (2026, 5, 19, 12, 4, 14))},
     "Wed, 03 Jun 2026 13:54:00 GMT",
     {"5.6.A:Maryland:Residential / March 2026": ("2026-06-03", "reissued_after_release", "#notice_date=2026-06-03"),
      "6.4:2026-01:1998:2": ("2026-05-21", None, "#release_date=2026-05-21")},
     [("may2026.zip#Table_5_06_A.xlsx", "first_print_before_revision_not_captured")]),
    # august2024: released 2024-08-23; EIA rewrote 6.5 on 2024-08-27 and the ZIP went up that day
    # (13:49 GMT), with no notice: it opens then, and the first print it replaced is a Gap.
    ("august2024", PAGE_2024, {"Table_6_05.xlsx": (AUGUST2024_6_5, (2024, 8, 27, 7, 19, 28))},
     "Tue, 27 Aug 2024 13:49:00 GMT",
     {"6.5:64239:7V1": ("2024-08-27", "reissued_after_release", "#last_modified=Tue,%2027%20Aug%202024%2013:49:00%20GMT")},
     [("august2024.zip#Table_6_05.xlsx", "first_print_before_revision_not_captured")]),
    # september2022's shape: a member written one day and the ZIP up the next (6.5 written
    # 2022-09-28, Last-Modified 09-29 17:56:53 GMT). The member's date is not when it was public.
    ("august2024", PAGE_2024, {"Table_6_05.xlsx": (AUGUST2024_6_5, (2024, 8, 27, 7, 19, 28))},
     "Thu, 29 Aug 2024 17:56:53 GMT",
     {"6.5:64239:7V1": ("2024-08-29", "reissued_after_release", "#last_modified=Thu,%2029%20Aug%202024%2017:56:53%20GMT")},
     [("august2024.zip#Table_6_05.xlsx", "first_print_before_revision_not_captured")]),
], ids=["may2026-noticed", "august2024-unnoticed", "uploaded-after-written"])
def test_a_table_eia_rewrote_after_release_opens_when_it_was_rewritten(
        tmp_path: Path, name: str, page: str, members: dict[str, Any], uploaded: str,
        expect: dict[str, tuple[str, str | None, str]], gaps: list[tuple[str, str]]) -> None:
    _issue(tmp_path, name, members, uploaded)
    selection = {"issues": [name], "pages": [_page(tmp_path, "20260531021439", page)],
                 "notice": _capture(tmp_path, "page/revision-notice-20261106.html", NOTICE,
                                    f"{PAGE_URL}includes/revision-notice.php")}
    run = EiaElectricityEpmAdapter(tmp_path, selection).run(run_id="t")
    records = {record.logical_key: record for record in run.records}
    assert {key: (records[key].available_at, records[key].payload["flag"]) for key in expect} == \
        {key: (_end_of_day_ny(day), flag) for key, (day, flag, _) in expect.items()}
    assert all(records[key].availability.reference.endswith(tail) for key, (_, _, tail) in expect.items())
    assert [(gap.locator, gap.reason) for gap in run.gaps] == gaps
    if name == "may2026":
        assert records["5.6.A:Maryland:Residential / March 2026"].payload["value"] == "22.2"
        # Without the notice page the issue cannot be dated: Gaps, as for any missing capture.
        missing = EiaElectricityEpmAdapter(tmp_path, selection | {"notice": "page/absent.html"}).run(run_id="t")
        assert not missing.records and [gap.reason for gap in missing.gaps] == [
            "notice_unavailable:FileNotFoundError", "revision_notice_unavailable"]
        del selection["notice"]
        with pytest.raises(ValueError, match="revision-notice page"):
            EiaElectricityEpmAdapter(tmp_path, selection)


@pytest.mark.parametrize(("table", "rows", "merges", "data_month", "cell"), [
    # january2017 6.1.A: "Distributed" solar, renamed "Small Scale" from february2017.
    ("6.1.A", [[("Table 6.1.A. Net Summer Capacity for Utility Scale Solar Photovoltaic and Distributed Solar "
                 "Photovoltaic Capacity (Megawatts)")], ["2008 - November 2016"],
               ["Period", "Utility Solar\nPhotovoltaic", "Estimated Distributed Solar Photovoltaic",
                "Estimated Total Solar Photovoltaic"], ["Year 2016"], ["Sept", 7215.1, 6749.8, 13964.9]], [],
     "2016-11", ("Year 2016 | Sept", "Estimated Small Scale Solar Photovoltaic", "6749.8", "2016-09", "2016-09")),
    # september2019 6.7.A: before the october2019 rebuild ("Annual Factors", one column a fuel).
    ("6.7.A", [[("Table 6.7.A. Capacity Factors for Utility Scale Generators Primarily Using Fossil Fuels, January "
                 "2013-July 2019")],
               ["", "Coal", "Natural Gas", None, None, None, "Petroleum", None, None],
               ["Period", "\n", "Natural Gas Fired Combined Cycle", "Natural Gas Fired Combustion Turbine",
                "Steam Turbine", "Internal Combustion Engine", "Steam Turbine",
                "\nPetroleum Liquids Fired Combustion Turbine", "Internal Combustion Engine"],
               ["Annual Factors"], [2013, 0.598, 0.482, 0.049, 0.106, 0.061, 0.121, 0.008, 0.022]],
     ["C2:F2", "G2:I2", "A4:I4"], "2019-07", ("Annual Data | 2013", "Coal / Capacity Factor", "0.598", "2013", None)),
    # september2024 6.2.C: "Other Gases", renamed "Other Fossil Gas" from october2024.
    ("6.2.C", [[("Table 6.2.C. Net Summer Capacity of Utility Scale Units Using Primarily Fossil Fuels and by State, "
                 "July 2024 and 2023 (Megawatts)")],
               ["Census Division\nand State", "Natural Gas Fired\nCombined Cycle", None,
                "Natural Gas Fired\nCombustion Turbine", None, "Other Natural Gas", None, "Coal", None,
                "Petroleum\nCoke", None, "Petroleum\nLiquids", None, "Other Gases", None, "Total\nFossil Fuels", None],
               ["\n", *["July 2024", "July 2023"] * 8],
               ["Connecticut", 3923, 3919.4, 584, 587.6, 570.8, 557.2, 0, 0, 0, 0, 2208.7, 2208.7, 0, 0, 7286.5, 7272.9]],
     ["B2:C2", "D2:E2", "F2:G2", "H2:I2", "J2:K2", "L2:M2", "N2:O2", "P2:Q2"], "2024-07",
     ("Connecticut", "Other Fossil Gas / July 2024", "0", None, "2024-07")),
], ids=["6.1.A-2017", "6.7.A-2019", "6.2.C-2024"])
def test_a_renamed_header_keeps_its_keys(table: str, rows: list[list[Any]], merges: list[str], data_month: str,
                                         cell: tuple[str, str, str, str | None, str | None]) -> None:
    _, cells = read_table(openpyxl.load_workbook(io.BytesIO(_book(rows, merges))), table, data_month)
    row, column, value, period, observed = cell
    assert [(c.value, c.period, c.observed_month) for c in cells if (c.row, c.column) == (row, column)] == \
        [(value, period, observed)]


def test_layout_problems_are_gaps_and_other_errors_raise(tmp_path: Path) -> None:
    renamed = (JUNE2022_5_3[0][:2] + [["Period", "Residential", "Commercial", "Industrial", "Transport", "All Sectors"]]
               + JUNE2022_5_3[0][3:], JUNE2022_5_3[1])
    no_year = (AUGUST2024_6_5[0][:2] + [["Total", *AUGUST2024_6_5[0][2][1:]]], [])
    _issue(tmp_path, "june2022", {"Table_5_03.xlsx": (renamed, (2022, 7, 1, 11, 47, 42)),
                                  "Table_6_05.xlsx": (no_year, (2022, 7, 1, 11, 47, 42))})
    selection = {"issues": ["june2022"], "pages": [_page(tmp_path, "20220708220543", PAGE_2022_JULY)]}
    run = EiaElectricityEpmAdapter(tmp_path, selection).run(run_id="t")
    assert [gap.reason for gap in run.gaps] == [
        "layout_unrecognised:unknown header: new ['Transport'], missing ['Transportation']",
        "layout_unrecognised:listing row without a year: ['Total', 7, 63830]"]
    # A member that is no workbook at all is not a layout: it fails the run.
    _capture(tmp_path / "broken", "june2022.zip", _zip({"Table_5_03.xlsx": (b"not a workbook", (2022, 7, 1, 0, 0, 0))}),
             f"{PAGE_URL}archive/june2022.zip")
    _page(tmp_path / "broken", "20220708220543", PAGE_2022_JULY)
    # Without the ZIP's Last-Modified capture a re-issue could not be dated: the issue is a Gap.
    missing = EiaElectricityEpmAdapter(tmp_path / "broken", selection).run(run_id="t")
    assert not missing.records and [gap.reason for gap in missing.gaps] == ["capture_unavailable:FileNotFoundError"]
    _capture(tmp_path / "broken", "june2022.zip.last-modified", "Fri, 01 Jul 2022 15:47:42 GMT",
             f"{PAGE_URL}archive/june2022.zip")
    with pytest.raises(zipfile.BadZipFile):
        EiaElectricityEpmAdapter(tmp_path / "broken", selection).run(run_id="t")


def test_dating_copies_walk_past_the_issue_month_to_the_copy_naming_its_data_month(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The real daily copies around june2022's late release (2022-07-06): the June ones show the
    # May issue (data for March); the 07-08 copy shows June's (data for April).
    shows = {"20220623055202": PAGE_2022_MAY, "20220630093308": PAGE_2022_MAY, "20220701095425": PAGE_2022_MAY,
             "20220702105225": PAGE_2022_MAY, "20220705181529": PAGE_2022_MAY, "20220708220543": PAGE_2022_JULY,
             "20220709000000": PAGE_2022_JULY}
    fetched: list[str] = []
    monkeypatch.setattr(acquire, "daily_copies", lambda *args, **kwargs: sorted(shows))

    def capture_copy(raw_root: Path, url: str, stamp: str, name: str) -> str:
        fetched.append(stamp)
        return _page(raw_root, stamp, shows[stamp])

    monkeypatch.setattr(acquire, "capture_copy", capture_copy)
    assert dating_copies(tmp_path, ["2022-06"]) == [f"wayback/{stamp}/monthly.html" for stamp in fetched]
    assert fetched == ["20220630093308", "20220701095425", "20220702105225", "20220705181529", "20220708220543"]


def test_acquire_helpers() -> None:
    assert issue_names("2016-12", "2017-02") == ["december2016", "january2017", "february2017"]
    # A filtered ZIP keeps each member byte for byte with its own date (the re-issue evidence).
    body = _zip({"Table_5_03.xlsx": (b"a", (2026, 6, 2, 13, 8, 34)), "Table_2_01_A.xlsx": (b"b", (2026, 5, 19, 0, 0, 0))})
    [kept] = zipfile.ZipFile(io.BytesIO(_filtered_zip(body, ["Table_5_03.xlsx"]))).infolist()
    assert (kept.filename, kept.date_time) == ("Table_5_03.xlsx", (2026, 6, 2, 13, 8, 34))
