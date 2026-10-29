"""Synthetic EIA data browser workbooks (legacy .xls) for the EIA Source tests.

``dnav_workbook`` writes the layout ``worldreset.adapters._eia.dnav`` reads: a ``Contents`` sheet
with the release dates and each data sheet's latest date, then ``Data N`` sheets with the
``Sourcekey`` and ``Date`` rows and one row per date.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import date

import xlwt

DATE_STYLE = xlwt.easyxf(num_format_str="mmm dd, yyyy")


def _us(day: date) -> str:
    return f"{day.month}/{day.day}/{day.year}"


def dnav_workbook(release: date, next_release: date | None,
                  sheets: Sequence[tuple[Sequence[tuple[str, str]], Sequence[tuple[date, Sequence[float | str]]]]]) -> bytes:
    """``sheets``: per data sheet, its series ``(key, name)`` and its rows ``(date, values)``,
    a value "" for an empty cell."""
    book = xlwt.Workbook()
    contents = book.add_sheet("Contents")
    contents.write(1, 1, "Workbook Contents")
    contents.write(5, 1, "Worksheet Name")
    for index, (_, rows) in enumerate(sheets, 1):
        contents.write(5 + index, 1, f"Data {index}")
        contents.write(5 + index, 5, _us(max(day for day, _ in rows)))
    line = 7 + len(sheets)
    contents.write(line, 1, "Release Date:")
    contents.write(line, 2, _us(release))
    contents.write(line + 1, 1, "Next Release Date:")
    contents.write(line + 1, 2, _us(next_release) if next_release else "")
    for index, (series, rows) in enumerate(sheets, 1):
        sheet = book.add_sheet(f"Data {index}")
        sheet.write(0, 0, "Back to Contents")
        sheet.write(1, 0, "Sourcekey")
        sheet.write(2, 0, "Date")
        for column, (key, name) in enumerate(series, 1):
            sheet.write(1, column, key)
            sheet.write(2, column, name)
        for row, (day, values) in enumerate(rows, 3):
            sheet.write(row, 0, day, DATE_STYLE)
            for column, value in enumerate(values, 1):
                sheet.write(row, column, value)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()
