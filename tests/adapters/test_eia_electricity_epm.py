"""EIA Electric Power Monthly tables: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_electricity_epm.acquire import _filtered_zip, issue_names
from worldreset.adapters.eia_electricity_epm.adapter import EiaElectricityEpmAdapter, page_release
from worldreset.core.models import Record

CAPTURED = datetime(2026, 10, 29, tzinfo=UTC)
PAGE = ("<html><body><h1>Electric Power Monthly</h1><p>Data for August 2026</p>"
        "<p>Release Date: October 23, 2026</p><p>Next Release Date: November 24, 2026</p></body></html>")


def _book(rows: list[list[Any]], merges: list[str] = ()) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    for merged in merges:
        sheet.merge_cells(merged)
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def _state_table(month: str, prior: str, california: float) -> bytes:
    """Table 5.6.A's layout: two title lines, a merged sector row, a month row, states, notes."""
    return _book([["Table 5.6.A. Average Price of Electricity to Ultimate Customers by End-Use Sector,"],
                  [f"by State, {month} and {prior} (Cents per Kilowatthour)"],
                  ["", "Residential", None, "All Sectors", None],
                  ["Census Division\nand State", month, prior, month, prior],
                  ["California", california, 30.1, 24.0, "NM"],
                  ["U.S. Total", 17.6, 17.0, 13.6, 13.2],
                  ["Displayed values of zero may represent small values that round to zero. See Glossary."]],
                 ["B3:C3", "D3:E3"])


def _period_table(july: float) -> bytes:
    """Table 5.3's layout: a Period column and sections of years and months."""
    return _book([["Table 5.3. Average Price of Electricity to Ultimate Customers:"],
                  ["Total by End-Use Sector, 2014 - July 2026 (Cents per Kilowatthour)"],
                  ["Period", "Residential", "All Sectors"],
                  ["Annual Totals"], [2025, 17.1, 13.4],
                  ["Year 2026"], ["June", 17.9, 13.9], ["July", july, 14.2]],
                 ["A4:C4", "A6:C6"])


def _listing() -> bytes:
    return _book([["Table 6.4. Retired Utility Scale Generating Units by Operating Company, Plant, and Month, 2026"],
                  ["Year", "Month", "Entity ID", "Plant Name", "Plant State", "Plant ID", "Generator ID",
                   "Net Summer Capacity (MW)"],
                  [2026, 7, 3477, "Chicopee Hydro", "MA", 50832, "1", 1.2],
                  [2030, " ", 195, "Planned Retirement", "AL", 3, "2", 300],
                  ["NOTES:\nCapacity from facilities with a total generator nameplate capacity less than 1 MW are excluded."]])


def _zip(members: dict[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, body in members.items():
            archive.writestr(name, body)
    return stream.getvalue()


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The September 2026 issue (data for July) and the October issue (data for August), which
    revises July; today's page dates only the October issue."""
    september = _zip({"Table_5_06_A.xlsx": _state_table("July 2026", "July 2025", 33.21),
                      "Table_5_03.xlsx": _period_table(18.0),
                      "Table_2_01_A.xlsx": b"not in the scope"})
    october = _zip({"Table_5_06_A.xlsx": _state_table("August 2026", "August 2025", 33.9),
                    "Table_5_03.xlsx": _period_table(18.1), "Table_6_04.xlsx": _listing()})
    for name, body in (("september2026", september), ("october2026", october)):
        record_capture(raw_root, f"{name}.zip", f"https://www.eia.gov/electricity/monthly/archive/{name}.zip",
                       body, captured_at=CAPTURED)
    record_capture(raw_root, "page/live-20261029/monthly.html", "https://www.eia.gov/electricity/monthly/",
                   PAGE.encode(), captured_at=CAPTURED)
    return {"issues": ["september2026", "october2026"], "pages": ["page/live-20261029/monthly.html"],
            "release_day_fallback": "end_of_issue_month"}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.record_id: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = EiaElectricityEpmAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run.records)
    # The page dates the October issue: the end of 2026-10-23 in New York.
    california = records["eia-electricity-epm:5.6.A:California:Residential / August 2026:2026-10"]
    assert california.available_at == datetime(2026, 10, 24, 3, 59, 59, 999999, tzinfo=UTC)
    assert california.availability.precision == "day" and california.payload["data_month"] == "2026-08"
    assert california.payload == {
        "table": "5.6.A", "row": "California", "column": "Residential / August 2026", "value": "33.9",
        "period": None, "observed_month": "2026-08", "issue_month": "2026-10", "data_month": "2026-08",
        "listed": None, "flag": None,
        "table_title": "Table 5.6.A. Average Price of Electricity to Ultimate Customers by End-Use Sector, "
                       "by State, August 2026 and August 2025 (Cents per Kilowatthour)"}
    # No copy dates September: a Gap, and the development fallback opens it at the month's end.
    first = records["eia-electricity-epm:5.3:Year 2026 | July:Residential:2026-09"]
    assert first.available_at == datetime(2026, 10, 1, 3, 59, 59, 999999, tzinfo=UTC)
    assert first.payload["flag"] == "release_day_from_issue_month" and first.payload["value"] == "18"
    assert [gap.reason for gap in run.gaps] == ["release_day_unknown"]
    # The October issue revises July 2026 under the same logical key.
    revised = records["eia-electricity-epm:5.3:Year 2026 | July:Residential:2026-10"]
    assert revised.logical_key == first.logical_key and revised.payload["value"] == "18.1"
    assert revised.payload["observed_month"] == "2026-07"
    assert records["eia-electricity-epm:5.3:Annual Totals | 2025:All Sectors:2026-10"].payload["period"] == "2025"
    # A printed "NM" is kept as text; the notes and out-of-scope tables give nothing.
    assert records["eia-electricity-epm:5.6.A:California:All Sectors / July 2025:2026-09"].payload["value"] == "NM"
    # A listing table: one Record per unit, a planned year with no month kept as the year.
    units = [r for r in run.records if r.payload_kind == "listed_unit"]
    assert [u.logical_key for u in units] == ["6.4:2026-07:50832:1", "6.4:2030:3:2"]
    assert units[0].payload["listed"]["Plant Name"] == "Chicopee Hydro" and units[1].payload["observed_month"] is None
    assert run.extras["records_by_table"] == {"5.3": 12, "5.6.A": 16, "6.4": 2}


def test_without_the_fallback_an_undated_issue_has_no_records(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    del selection["release_day_fallback"]
    run = EiaElectricityEpmAdapter(tmp_path, selection).run(run_id="t")
    assert {record.vintage_key for record in run.records} == {"2026-10"}
    assert [gap.reason for gap in run.gaps] == ["release_day_unknown"]


def test_an_unknown_layout_and_a_missing_zip_are_gaps(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    record_capture(tmp_path, "august2026.zip", "https://www.eia.gov/electricity/monthly/archive/august2026.zip",
                   _zip({"Table_1_01.xlsx": _book([["Table 1.1."], ["Fuel", "Coal"], ["x", 1]])}),
                   captured_at=CAPTURED)
    selection["issues"] = ["july2026", "august2026"]
    run = EiaElectricityEpmAdapter(tmp_path, selection).run(run_id="t")
    reasons = sorted(gap.reason for gap in run.gaps)
    assert "capture_unavailable:FileNotFoundError" in reasons
    assert "layout_unrecognised:no known stub header" in reasons
    assert not run.records


def test_page_release_and_acquire_helpers() -> None:
    from datetime import date
    assert page_release(PAGE) == ("2026-08", date(2026, 10, 23))
    assert page_release("<p>no date</p>") is None
    assert issue_names("2016-12", "2017-02") == ["december2016", "january2017", "february2017"]
    body = _zip({"Table_5_03.xlsx": b"a", "Table_2_01_A.xlsx": b"b"})
    assert zipfile.ZipFile(io.BytesIO(_filtered_zip(body, ["Table_5_03.xlsx"]))).namelist() == ["Table_5_03.xlsx"]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: table cells and listed units."""
    return list(EiaElectricityEpmAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def test_dating_copies_fetch_only_until_a_copy_dates_the_month(tmp_path: Path, monkeypatch: Any) -> None:
    from worldreset.adapters.eia_electricity_epm import acquire

    pages = {"20260930120000": "September 25, 2026", "20260920120000": "August 26, 2026",
             "20261031120000": "October 23, 2026"}
    fetched: list[str] = []
    monkeypatch.setattr(acquire, "list_copies", lambda *args, **kwargs: sorted(pages))

    def capture_copy(raw_root: Path, url: str, stamp: str, name: str) -> str:
        fetched.append(stamp)
        filename = f"wayback/{stamp}/{name}"
        (raw_root / filename).parent.mkdir(parents=True, exist_ok=True)
        (raw_root / filename).write_text(f"<p>Release Date: {pages[stamp]}</p>")
        return filename

    monkeypatch.setattr(acquire, "capture_copy", capture_copy)
    saved = acquire.dating_copies(tmp_path, ["2026-09", "2026-10"])
    # The month's last copy dates September; the 09-20 copy is never fetched.
    assert fetched == ["20260930120000", "20261031120000"]
    assert saved == ["wayback/20260930120000/monthly.html", "wayback/20261031120000/monthly.html"]
