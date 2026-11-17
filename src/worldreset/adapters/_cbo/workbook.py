"""Read CBO projection workbooks through fixed templates; anything else fails closed.

Only cached values are read (``data_only=True``); a formula without one is not a value. A sheet
that does not fit its template raises ``TemplateError`` and becomes a Gap; nothing is guessed.

Budget (51118): every visible sheet named "Table 1-1" or "Table 1-4, Supplement" (table ``1-4
Supplement``). The header row holds the fiscal years ("Actual, 2018", 2019 ...) and the totals
("2020-2024"); the unit line ("Billions of Dollars", "In Billions of Dollars") sits above or just
below it, and a later line such as "As a Percentage of Gross Domestic Product" switches the unit.
Each line is a label and its values; its depth is the label's column, then its cell indent. The
section path is the headings above it (labels without values, and banners centred over the
columns such as "Legislative Changes") and the shallower lines it sits under ("Total" over
"On-budget"). A line may name its own unit ("As a percentage of GDP", "... (Percent)").
Superscript footnote marks are dropped from labels. Two lines with one key fail the table.

Economic (51135): the sheets named Quarterly, Calendar Year and Fiscal Year. Their header row holds
the periods (2017Q1; years) and a "Units" column; each line is a variable label with its unit, and
an unlabelled line below it is the same variable in another unit (its printed rate, "Percentage
change, annual rate"); a label without values heads a section.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, replace
from typing import Any

import openpyxl
from openpyxl.cell.rich_text import CellRichText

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
_TOTAL = re.compile(r"^(?:Total,?\s*)?((?:19|20)\d{2})\s*[-–]\s*((?:19|20)\d{2})$", re.IGNORECASE)
_QUARTER = re.compile(r"^((?:19|20)\d{2})\s*Q([1-4])$|^Q([1-4])$", re.IGNORECASE)
_TABLE_NAME = re.compile(r"^(?:Table\s+)?(" + TABLE_ID + r")(,?\s*Supplement)?\b")
_UNIT_LINE = re.compile(r"^(?:In\s+)?(billions of dollars|millions of dollars|percent(?:age)?s? of (?:gross domestic "
                        r"product|GDP)|percent|as a percentage of (?:gross domestic product|GDP))\b", re.IGNORECASE)
_OWN_UNIT = re.compile(r"\((percent|(?:thousands|millions|billions|trillions) of dollars)\)$", re.IGNORECASE)
_STOP = re.compile(r"^(?:Source|Sources|Notes?|Data source|\*|[a-z]\.)\b[:.]?", re.IGNORECASE)


def open_book(data: bytes) -> Any:
    return openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=False, rich_text=True)


def _text(value: Any) -> str:
    """A cell's text with whitespace collapsed and superscript footnote marks dropped
    ("Off-budget" + superscript "a")."""
    if isinstance(value, CellRichText):
        value = "".join(part if isinstance(part, str) else
                        "" if part.font is not None and part.font.vertAlign == "superscript" else part.text
                        for part in value)
    return " ".join(value.split()) if isinstance(value, str) else ""


def _number(value: Any) -> float | None:
    # Nine decimals: a recalculated total differs from the same total by float noise (120.86800000000001).
    return round(float(value), 9) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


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


def _level(cell: Any, column: int) -> int:
    """How deep a label sits: its column first, then its cell indent."""
    return column * 10 + int((cell.alignment.indent if cell.has_style else 0) or 0)


def _lines(sheet: Any, header: int, periods: dict[int, str], unit: str | None, table: str, title: str,
           label_columns: range, unit_column: int | None = None) -> list[Row]:
    """The value lines under a header row. A line's level is the column of its label. ``stack``
    holds what a line sits under: headings (labels without values) and, until the next rule row
    ("_____"), the value lines above it at a shallower level ("Total" over "On-budget")."""
    rows: list[Row] = []
    stack: list[tuple[int, str, bool, int]] = []          # level, text, is a heading, row number
    previous: tuple[str, str] | None = None
    for number, cells in enumerate(sheet.iter_rows(min_row=header + 1), start=header + 1):
        labelled = [(_level(cells[c], c), _text(cells[c].value)) for c in label_columns
                    if c < len(cells) and _text(cells[c].value)]
        values = {periods[c]: _number(cells[c].value) for c in periods if c < len(cells)}
        values = {period: value for period, value in values.items() if value is not None}
        if not values:
            words = [_text(cell.value) for cell in cells if _text(cell.value)]
            if not words:                   # a blank row ends the parents too
                stack = [entry for entry in stack if entry[2]]
                continue
            if words and all(set(word) <= {"_", "-", "–", "—", " "} for word in words):
                stack = [entry for entry in stack if entry[2]]        # a rule row ends the parents
                continue
            if (switched := next((u for u in map(_unit, words) if u), None)) is not None:
                unit, stack = switched, []
                continue
            if not labelled:              # a centred banner over the columns ("Legislative Changes")
                stack = [(-1, " ".join(words), True, number)] if words else stack
                continue
            level, label = labelled[-1]
            if _STOP.match(label) and rows:
                break
            stack = [entry for entry in stack if entry[0] < level] + [(level, label, True, number)]
            continue
        row_unit = unit
        if unit_column is not None and unit_column < len(cells) and _text(cells[unit_column].value):
            row_unit = _text(cells[unit_column].value)
        if not labelled:
            # The same variable in another unit: "Percentage change, annual rate" under "Real GDP".
            if unit_column is not None and row_unit and previous is not None:
                rows += [Row(table, title, previous[0], previous[1], row_unit, period, value, number)
                         for period, value in values.items()]
            continue
        level, label = labelled[-1]
        latest = max((entry[3] for entry in stack if entry[2]), default=0)
        stack = [entry for entry in stack if entry[0] < level
                 or (entry[2] and entry[3] == latest == number - 1)]
        # A line can name its own unit: "As a percentage of GDP", "... (Percent)", "... (Trillions of dollars)".
        own = _OWN_UNIT.search(label)
        row_unit = _unit(label) or (own[1].lower() if own else None) or row_unit
        if not row_unit:
            raise TemplateError(f"no unit for row {number}")
        section = " / ".join(entry[1] for entry in stack)
        rows += [Row(table, title, section, label, row_unit, period, value, number)
                 for period, value in values.items()]
        stack.append((level, label, False, number))
        previous = (section, label)
    keys = [row.key() for row in rows]
    if len(set(keys)) != len(keys):
        twice = sorted({" | ".join(key) for key in keys if keys.count(key) > 1})[:3]
        raise TemplateError(f"lines share a key: {twice}")
    return rows


def budget_rows(book: Any) -> tuple[dict[str, list[Row]], dict[str, str]]:
    """Rows per table, and the reason each table sheet that fails its template does. A table is a
    visible sheet named "Table 1-1" or "Table 1-4, Supplement" (table ``1-4 Supplement``)."""
    tables: dict[str, list[Row]] = {}
    failed: dict[str, str] = {}
    for sheet in book.worksheets:
        match = _TABLE_NAME.match(sheet.title.strip())
        if match is None or sheet.sheet_state != "visible":
            continue
        table = match[1] + (" Supplement" if match[2] else "")
        try:
            tables[table] = _budget_sheet(sheet, table)
        except TemplateError as error:
            failed[table] = str(error)
    return tables, failed


def _budget_sheet(sheet: Any, table: str) -> list[Row]:
    title, unit = "", None
    for number, cells in enumerate(sheet.iter_rows(max_row=30), start=1):
        periods = {c: p for c, cell in enumerate(cells) if (p := _budget_period(cell.value))}
        years = sum(1 for p in periods.values() if "-" not in p)
        if len(periods) >= 3 and years >= 2 and not any(_text(cell.value) for cell in cells[:min(periods)]):
            rows = _lines(sheet, number, periods, unit, table, title, range(min(periods)))
            if not rows:
                raise TemplateError("no values under the header")
            return rows
        for cell in cells:
            text = _text(cell.value)
            if not text:
                continue
            if not title and re.match(r"(?:Supplement to )?Table\b", text):
                title = re.sub(r"^(?:Supplement to )?Table\s+" + TABLE_ID + r"\.?\s*", "", text) or title
            elif unit is None and _unit(text.strip("()")) is not None:
                unit = _unit(text.strip("()"))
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
            rows = _lines(sheet, number, periods, None, frequency, frequency, labels, unit_column)
            if not rows:
                raise TemplateError("no values under the header")
            return [replace(r, table=frequency, table_title=f"{frequency} projections") for r in rows]
        previous = cells
    raise TemplateError("no header row of periods in the first 30 rows")
