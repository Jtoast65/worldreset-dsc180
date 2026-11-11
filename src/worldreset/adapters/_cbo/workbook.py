"""Read CBO projection workbooks through fixed templates; anything else fails closed.

Only cached values are read (``data_only=True``); a formula without one is not a value. A sheet
that does not fit its template raises ``TemplateError`` and becomes a Gap; nothing is guessed.

Budget (51118): every sheet whose name or first cells name a table ("Table 1-1", "1-1"). Above a
header row of fiscal years (four or more years in one row) sit the title and the unit line ("In
billions of dollars"); below it each line is a label and its values. A line with a label and no
values heads a section (the section path follows the label's indent); a line such as "As a
percentage of gross domestic product" switches the unit. "Total, 2020-2024" columns are periods
of their own.

Economic (51135): the sheets named Quarterly, Calendar Year and Fiscal Year. Their header row holds
the periods (2017Q1 or "2017" over "Q1"; years) and a "Units" column; each line is a variable label
with its unit; a label without values heads a section.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, replace
from typing import Any

import openpyxl

from worldreset.adapters._cbo.notes import TABLE_ID


class TemplateError(ValueError):
    """The sheet does not have the template its family reads."""


@dataclass(frozen=True)
class Row:
    """One printed value. ``table`` is the budget table number or the economic frequency."""
    table: str
    table_title: str
    section: str          # "Revenues / Individual income taxes"; "" at the top level
    label: str
    unit: str
    period: str           # "2020", "2020-2024", "2017Q1"
    value: float
    position: int         # the line's row number, to tell a relabeled line from a new one

    def key(self) -> tuple[str, str, str, str, str]:
        return (self.table, self.section, self.label, self.unit, self.period)


_YEAR = re.compile(r"^(?:FY\s*|Actual,?\s*)?((?:19|20)\d{2})$", re.IGNORECASE)
_TOTAL = re.compile(r"^Total,?\s*((?:19|20)\d{2})\s*[-–]\s*((?:19|20)\d{2})$", re.IGNORECASE)
_QUARTER = re.compile(r"^((?:19|20)\d{2})\s*Q([1-4])$|^Q([1-4])$", re.IGNORECASE)
_TABLE_NAME = re.compile(r"^(?:Table\s+)?(" + TABLE_ID + r")\b")
_UNIT_LINE = re.compile(r"^(?:In\s+)?(billions of dollars|millions of dollars|percent(?:age)?s? of (?:gross domestic "
                        r"product|GDP)|percent|as a percentage of (?:gross domestic product|GDP))\b", re.IGNORECASE)
_STOP = re.compile(r"^(?:Source|Sources|Notes?|Data source|\*|[a-z]\.)\b[:.]?", re.IGNORECASE)


def open_book(data: bytes) -> Any:
    return openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=False)


def _text(value: Any) -> str:
    return " ".join(str(value).split()) if isinstance(value, str) else ""


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _unit(text: str) -> str | None:
    match = _UNIT_LINE.match(text)
    if match is None:
        return None
    unit = match[1].lower()
    return "percent of GDP" if ("gdp" in unit or "domestic" in unit) else unit


def texts(book: Any) -> list[str]:
    """Every text cell of the workbook, sheet by sheet (the Contents sheet first)."""
    sheets = sorted(book.worksheets, key=lambda sheet: sheet.title.lower() != "contents")
    return [_text(cell.value) for sheet in sheets for row in sheet.iter_rows() for cell in row
            if _text(cell.value)]


def contents_text(book: Any) -> str:
    for sheet in book.worksheets:
        if sheet.title.strip().lower() == "contents":
            return " ".join(_text(cell.value) for row in sheet.iter_rows() for cell in row if _text(cell.value))
    raise TemplateError("no Contents sheet")


def _budget_period(value: Any) -> str | None:
    number = _number(value)
    if number is not None and number.is_integer() and 1990 <= number <= 2060:
        return str(int(number))
    text = _text(value)
    if (year := _YEAR.match(text)) is not None:
        return year[1]
    if (total := _TOTAL.match(text)) is not None:
        return f"{total[1]}-{total[2]}"
    return None


def _indent(cell: Any, text: str) -> int:
    level = int(getattr(cell.alignment, "indent", 0) or 0) if cell.has_style else 0
    return level + (len(str(cell.value)) - len(str(cell.value).lstrip(" "))) // 2


def _lines(sheet: Any, header: int, periods: dict[int, str], unit: str, table: str, title: str,
           label_columns: range, unit_column: int | None = None) -> list[Row]:
    rows: list[Row] = []
    stack: list[tuple[int, str]] = []
    for number, cells in enumerate(sheet.iter_rows(min_row=header + 1), start=header + 1):
        labelled = [(cells[c], _text(cells[c].value)) for c in label_columns if c < len(cells) and _text(cells[c].value)]
        values = {periods[c]: _number(cells[c].value) for c in periods if c < len(cells)}
        values = {period: value for period, value in values.items() if value is not None}
        if not labelled:
            continue
        cell, label = labelled[-1]
        if not values:
            if _STOP.match(label) and rows:
                break
            if (switched := _unit(label)) is not None:
                unit, stack = switched, []
                continue
            level = _indent(cell, label)
            stack = [entry for entry in stack if entry[0] < level] + [(level, label)]
            continue
        row_unit = unit
        if unit_column is not None and unit_column < len(cells) and _text(cells[unit_column].value):
            row_unit = _text(cells[unit_column].value)
        level = _indent(cell, label)
        section = " / ".join(text for depth, text in stack if depth <= level and text != label)
        rows += [Row(table, title, section, label, row_unit, period, value, number)
                 for period, value in values.items()]
    return rows


def budget_rows(book: Any) -> tuple[dict[str, list[Row]], dict[str, str]]:
    """Rows per table, and the reason each table sheet that fails its template does."""
    tables: dict[str, list[Row]] = {}
    failed: dict[str, str] = {}
    for sheet in book.worksheets:
        if sheet.title.strip().lower() == "contents":
            continue
        top = [_text(cell.value) for row in sheet.iter_rows(max_row=3) for cell in row if _text(cell.value)]
        match = _TABLE_NAME.match(sheet.title.strip()) or next(
            (m for m in (_TABLE_NAME.match(text) for text in top if text.startswith("Table")) if m), None)
        if match is None:
            continue
        table = match[1]
        try:
            tables[table] = _budget_sheet(sheet, table)
        except TemplateError as error:
            failed[table] = str(error)
    return tables, failed


def _budget_sheet(sheet: Any, table: str) -> list[Row]:
    title, unit = "", None
    for number, cells in enumerate(sheet.iter_rows(max_row=30), start=1):
        periods = {c: p for c, cell in enumerate(cells) if (p := _budget_period(cell.value))}
        if sum(1 for p in periods.values() if "-" not in p) >= 4:
            first = min(periods)
            if unit is None:
                raise TemplateError("no unit line above the header")
            rows = _lines(sheet, number, periods, unit, table, title, range(first))
            if not rows:
                raise TemplateError("no values under the header")
            return rows
        for cell in cells:
            text = _text(cell.value)
            if not text:
                continue
            if not title and text.startswith("Table"):
                title = re.sub(r"^Table\s+" + TABLE_ID + r"\.?\s*", "", text)
            elif _unit(text) is not None and unit is None:
                unit = _unit(text)
    raise TemplateError("no row of fiscal years in the first 30 rows")


ECONOMIC_SHEETS = {"quarterly": "quarterly", "calendar year": "calendar year", "fiscal year": "fiscal year"}


def _frequency(title: str) -> str | None:
    name = re.sub(r"^\d+\.\s*", "", title.strip()).lower()
    return next((freq for key, freq in ECONOMIC_SHEETS.items() if name.startswith(key)), None)


def economic_rows(book: Any) -> tuple[dict[str, list[Row]], dict[str, str]]:
    sheets: dict[str, list[Row]] = {}
    failed: dict[str, str] = {}
    for sheet in book.worksheets:
        frequency = _frequency(sheet.title)
        if frequency is None:
            continue
        try:
            sheets[frequency] = _economic_sheet(sheet, frequency)
        except TemplateError as error:
            failed[frequency] = str(error)
    if not sheets and not failed:
        raise TemplateError("no Quarterly, Calendar Year or Fiscal Year sheet")
    return sheets, failed


def _economic_periods(cells: tuple[Any, ...], above: tuple[Any, ...] | None, frequency: str) -> dict[int, str]:
    periods: dict[int, str] = {}
    year = None
    for c, cell in enumerate(cells):
        text = _text(cell.value) or (str(int(cell.value)) if _number(cell.value) is not None
                                     and float(cell.value).is_integer() else "")
        if frequency == "quarterly":
            match = _QUARTER.match(text)
            if match and match[1]:
                periods[c] = f"{match[1]}Q{match[2]}"
            elif match and above is not None:
                over = _budget_period(above[c].value) if c < len(above) else None
                year = over or year
                if year:
                    periods[c] = f"{year}Q{match[3]}"
        elif (found := _budget_period(cell.value)) and "-" not in found:
            periods[c] = found
    return periods


def _economic_sheet(sheet: Any, frequency: str) -> list[Row]:
    previous = None
    for number, cells in enumerate(sheet.iter_rows(max_row=30), start=1):
        periods = _economic_periods(cells, previous, frequency)
        if len(periods) >= 4:
            first = min(periods)
            unit_column = next((c for c in range(first) if _text(cells[c].value).lower() == "units"), None)
            if unit_column is None and previous is not None:
                unit_column = next((c for c in range(min(first, len(previous)))
                                    if _text(previous[c].value).lower() == "units"), None)
            if unit_column is None:
                raise TemplateError("no Units column")
            labels = range(unit_column)
            rows = _lines(sheet, number, periods, "", frequency, frequency, labels, unit_column)
            rows = [r for r in rows if r.unit]
            if not rows:
                raise TemplateError("no values under the header")
            return [replace(r, table=frequency, table_title=f"{frequency} projections") for r in rows]
        previous = cells
    raise TemplateError("no header row of periods in the first 30 rows")
