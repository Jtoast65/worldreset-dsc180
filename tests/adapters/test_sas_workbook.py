"""The shared SAS workbook reader on real Philadelphia Fed workbooks.

``sas_workbooks/employ_level_first_second_third.xlsx`` is the Real-Time Data Set file as served on
2026-11-13 (``.../real-time-data/data-files/xlsx/employ_level_first_second_third.xlsx``). SAS
saved it at 9:22 and wrote that time as ``T 9:22:12``, which openpyxl refuses to parse.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import openpyxl
import pytest

from worldreset.adapters.sas_workbook import read_sheet, sheet_names

ROOT = Path(__file__).resolve().parents[2]
SAVED_BEFORE_TEN = Path(__file__).parent / "sas_workbooks" / "employ_level_first_second_third.xlsx"


def test_a_workbook_saved_before_ten_reads_although_openpyxl_rejects_it() -> None:
    with pytest.raises(TypeError):
        openpyxl.load_workbook(SAVED_BEFORE_TEN, read_only=True, data_only=True)
    assert sheet_names(SAVED_BEFORE_TEN) == ["NOTES", "DATA"]
    rows = read_sheet(SAVED_BEFORE_TEN, "DATA")
    assert rows[4] == ["Date", "First", "Second", "Third", "Most_Recent"]
    by_month = {row[0]: row[1:] for row in rows[5:] if row}
    assert by_month["2020:04"] == [-20500.0, -20687.0, -20787.0, -20469.0]
    assert by_month["2025:10"] == ["#N/A", "#N/A", "#N/A", -140.0]     # an error cell, kept as text


@pytest.mark.parametrize("workbook", ["samples/rtdsm/pcpi_first_second_third.xlsx",
                                      "samples/spf/Median_RECESS_Level.xlsx"])
def test_every_cell_equals_openpyxls_on_a_workbook_it_opens(workbook: str) -> None:
    path = ROOT / workbook
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    assert sheet_names(path) == book.sheetnames
    for name in book.sheetnames:
        expected = _values(list(row) for row in book[name].iter_rows(values_only=True))
        assert _values(read_sheet(path, name)) == expected


def _values(rows: Iterable[list[object]]) -> list[list[object]]:
    """Rows without trailing empty cells or trailing empty rows: openpyxl pads rows to the
    sheet's width, and the two count an empty last row differently."""
    out = [_trimmed(row) for row in rows]
    while out and not out[-1]:
        out.pop()
    return out


def _trimmed(row: list[object]) -> list[object]:
    while row and row[-1] is None:
        row = row[:-1]
    return row
