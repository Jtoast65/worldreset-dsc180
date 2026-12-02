"""Reading one Advance Monthly Retail report: its PDF (``advYYMM.pdf``, or a release-day copy of
``marts_current.pdf``), its spreadsheet twin (``rsYYMM.xls`` / ``.xlsx``), and the release-day
table ``MARTSreleasedates.xlsx``.

The twin gives each table's rows (NAICS code, kind of business) and columns; the PDF gives the
numbers a print shows. A row of the twin and the PDF's row in the same place must print the same
numbers, so a print's values always come from the PDF it is, read through the twin's layout.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from typing import Any

import openpyxl
import pypdf
import xlrd

MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
# "(*)" not available, "(S)" below publication standards, "(NA)" not available; 2018-09 and
# 2018-10 print "*" bare.
MARKS = ("(*)", "(S)", "(NA)", "(X)", "(Z)", "*", "S", "NA")
_MARK = r"\(\*\)|\(S\)|\(NA\)|\(X\)|\(Z\)|\*|NA|S"
_INTEGER = re.compile(rf"(?:{_MARK}|\d{{1,3}}(?:,\d{{3}})*)")
_PERCENT = re.compile(rf"(?:{_MARK}|-?\d{{1,3}}\.\d)")
# A row's numbers at the end of its line, as pypdf reads them: spaced, or run together or split
# inside a number ("4,214,16 9", "85,77684,406", 2020-09), after the label's leaders.
_TAIL = re.compile(rf"(?:(?:{_MARK}|[\d,.\-])+\s*)+$")
# "8:30 AM ED T" (2022-09-15) and "December 14, 2023" (2023-12-14) are printed too.
_RELEASE = re.compile(r"FOR RELEASE AT (\d{1,2}):(\d{2}) ([AP])M E ?[DS] ?T, [A-Z]+, ([A-Z]+) (\d{1,2}), (\d{4})",
                      re.IGNORECASE)
_TITLE = re.compile(r"ADVANCE MONTHLY SALES FOR RETAIL AND FOOD SERVICES, ([A-Z]+) (\d{4})", re.IGNORECASE)
_MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august",
                "september", "october", "november", "december")
TABLE1_VALUES = 12      # n-month total, % chg., 5 months not adjusted, 5 months adjusted
TABLE2_VALUES = 6       # advance and preliminary month from prior month and year, 3 months
FLAGS = {"(a)": "advance", "(p)": "preliminary", "(r)": "revised"}


def month_add(month: str, by: int) -> str:
    """``2020-04`` shifted by ``by`` months."""
    year, number = (int(part) for part in month.split("-"))
    index = year * 12 + number - 1 + by
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def report_of(stem: str) -> str:
    """``adv2004`` or ``rs2004`` -> ``2020-04``."""
    found = re.fullmatch(r"(?:adv|rs)(\d{2})(\d{2})", stem)
    if not found:
        raise ValueError(f"not a report file: {stem}")
    return f"20{found.group(1)}-{found.group(2)}"


# --- the twin ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Row:
    naics: str          # the printed code ("4411,4412"), or a slug of the label for a total;
                        # a second row with the same code adds its label's slug
    code: str | None    # the printed code, or None
    line: str           # the kind of business as printed, without leaders or footnote marks
    cells: tuple[Any, ...]


def _sheet(path: Path, name: str) -> list[list[Any]]:
    if path.suffix == ".xls":
        book = xlrd.open_workbook(str(path))
        sheet = book.sheet_by_name(name)
        return [sheet.row_values(index) for index in range(sheet.nrows)]
    book = openpyxl.load_workbook(io.BytesIO(_transitional(path.read_bytes())),
                                  read_only=True, data_only=True, keep_links=False)
    try:
        return [list(row) for row in book[name].iter_rows(values_only=True)]
    finally:
        book.close()


_STRICT = ((b"http://purl.oclc.org/ooxml/spreadsheetml/main",
            b"http://schemas.openxmlformats.org/spreadsheetml/2006/main"),
           (b"http://purl.oclc.org/ooxml/officeDocument/relationships",
            b"http://schemas.openxmlformats.org/officeDocument/2006/relationships"),
           (b"http://purl.oclc.org/ooxml/drawingml/main",
            b"http://schemas.openxmlformats.org/drawingml/2006/main"))


def _transitional(body: bytes) -> bytes:
    """A Strict Open XML workbook (rs2501, rs2601) in the transitional namespaces openpyxl
    reads, without its external links; cells keep their stored values."""
    source = zipfile.ZipFile(io.BytesIO(body))
    if b"purl.oclc.org/ooxml" not in source.read("xl/workbook.xml"):
        return body
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item)
            if item.filename.endswith((".xml", ".rels")):
                for strict, transitional in _STRICT:
                    data = data.replace(strict, transitional)
                data = data.replace(b' conformance="strict"', b"")
            if item.filename == "xl/workbook.xml":
                data = re.sub(rb"<externalReferences>.*?</externalReferences>|<definedNames>.*?</definedNames>",
                              b"", data, flags=re.DOTALL)
            target.writestr(item, data)
    return out.getvalue()


def _text(cell: Any) -> str:
    if cell is None:
        return ""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    return str(cell)


def clean_label(text: str) -> str:
    """"GAFO4………" -> "GAFO"; leaders, footnote digits and runs of spaces removed."""
    text = re.sub(r"[.…·]{2,}.*$|\s+\.\s*$|…+", " ", text.replace("\xa0", " "))
    text = re.sub(r"\s+", " ", text).strip(" .")
    return re.sub(r"(?<=[A-Za-z)])\d$", "", text)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _filled(cell: Any) -> bool:
    return isinstance(cell, (int, float)) or (isinstance(cell, str) and cell.strip() in MARKS)



def table_rows(sheet: list[list[Any]], values: int) -> list[Row]:
    """The data rows of a twin table: a code and label (which may run over several rows) and
    ``values`` cells after them. Reading stops at the first footnote."""
    rows: list[Row] = []
    code, parts = None, []
    for raw in sheet:
        cells = list(raw) + [None] * (2 + values - len(raw))
        first, label = _text(cells[0]).strip(), _text(cells[1])
        if first.startswith(("(", "Source")):
            if rows:
                break
            continue
        data = cells[2:2 + values]
        if first:
            code, parts = first, []
        if label.strip():
            parts.append(label)
        if not any(_filled(cell) for cell in data):
            if not label.strip() and not first:
                code, parts = None, []
            continue
        if not all(_filled(cell) for cell in data):
            raise ValueError(f"row {clean_label(' '.join(parts))!r} has empty cells")
        line = clean_label(" ".join(parts))
        printed = re.sub(r"\s*,\s*", ",", code) if code else None
        name = printed or slug(line)
        if any(row.naics == name for row in rows):
            # 2017-2018 print 4521 twice: "Department stores (ex. L.D.)" and "(incl. L.D.)".
            name = f"{name}:{slug(line)}"
        rows.append(Row(name, printed, line, tuple(data)))
        code, parts = None, []
    names = [row.naics for row in rows]
    if len(set(names)) != len(names):
        raise ValueError("two rows share a code and a label")
    if not rows:
        raise ValueError("table has no rows")
    return rows


@dataclass(frozen=True)
class Twin:
    report: str
    total_months: int               # the n of the "n Month Total" column
    flags: tuple[str | None, ...]   # flag of each of the 10 month columns
    table1: list[Row]
    table2: list[Row]


def read_twin(path: Path, report: str) -> Twin:
    """The twin's two tables, its header checked against the report month."""
    sheet = _sheet(path, "Table 1.")
    header = next((i for i, row in enumerate(sheet) if _text(row[0]).startswith("NAICS")), None)
    if header is None:
        raise ValueError("Table 1 has no header")
    total = re.match(r"(\d+) Month Total", _text(sheet[header][2]))
    if not total:
        raise ValueError("Table 1 has no n Month Total column")
    months = [_text(cell) for cell in sheet[header + 1][4:14]]
    expected = [month_add(report, by) for by in (0, -1, -2, -12, -13)] * 2
    for printed, month in zip(months, expected, strict=True):
        if printed.strip().lower()[:3] != MONTHS[int(month[5:]) - 1]:
            raise ValueError(f"Table 1 column {printed!r} is not {month}")
    # A year heads the first column of its months in each half ("2017 2016 . . 2015" in a
    # January report): each column's year is the nearest one to its left in its half.
    for column, month in zip(range(4, 14), expected, strict=True):
        half = range(4 if column < 9 else 9, column + 1)
        years = [sheet[header][c] for c in half if isinstance(sheet[header][c], (int, float))]
        if not years or int(years[-1]) != int(month[:4]):
            raise ValueError(f"Table 1 column {column} is not of {month[:4]}")
    flags = tuple(_text(cell).strip() or None for cell in sheet[header + 2][4:14])
    return Twin(report, int(total.group(1)), flags, table_rows(_body(sheet), TABLE1_VALUES),
                table_rows(_body(_sheet(path, "Table 2.")), TABLE2_VALUES))


def _body(sheet: list[list[Any]]) -> list[list[Any]]:
    """A table's rows from its first line, "Retail & food services, total"."""
    for index, row in enumerate(sheet):
        if len(row) > 1 and _text(row[1]).strip().startswith("Retail & food services"):
            return sheet[index:]
    raise ValueError("table has no Retail & food services line")


def printed(cell: Any, percent: bool) -> str:
    """A twin cell as the PDF prints it: "1,844,720", "-4.3", "(*)"."""
    if isinstance(cell, str):
        return cell.strip()
    return f"{cell:.1f}" if percent else f"{round(cell):,}"


def value(token: str) -> float | None:
    return None if token in MARKS else float(token.replace(",", ""))


# --- the PDF -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Pdf:
    report: str             # the month the title names
    release_day: date
    release_time: time
    table1: list[str]       # each row's numbers as printed, without spaces
    table2: list[str]


def _patterns(values: int) -> list[re.Pattern[str]]:
    if values == TABLE1_VALUES:         # the n-month total, its % change, then ten months
        return [_INTEGER, _PERCENT] + [_INTEGER] * (values - 2)
    return [_PERCENT] * values


def split(run: str, values: int) -> list[list[str]]:
    """Every way to read ``run`` (a row's numbers without spaces) as ``values`` numbers of the
    table's columns, up to two."""
    patterns = _patterns(values)
    found: list[list[str]] = []

    def walk(at: int, column: int, taken: list[str]) -> None:
        if len(found) > 1:
            return
        if column == values:
            if at == len(run):
                found.append(list(taken))
            return
        for end in range(len(run), at, -1):
            if patterns[column].fullmatch(run, at, end):
                walk(end, column + 1, [*taken, run[at:end]])

    walk(0, 0, [])
    return found


def _value_rows(text: str, values: int) -> list[str]:
    rows = []
    for line in text.splitlines():
        tail = _TAIL.search(line)
        if not tail:
            continue
        run = re.sub(r"\s+", "", tail.group(0)).lstrip(".,")
        if split(run, values):
            rows.append(run)
    return rows


def read_pdf(body: bytes) -> Pdf:
    """The release line, the title's month and the value rows of Tables 1 and 2."""
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    pages = [re.sub("[\u2010\u2011\u2012\u2013\u2212]", "-", (page.extract_text() or "").replace("\xa0", " "))
             for page in pypdf.PdfReader(io.BytesIO(body)).pages]
    whole = re.sub(r"\s+", " ", " ".join(pages[:2]))
    release, title = _RELEASE.search(whole), _TITLE.search(whole)
    if release is None or title is None:
        raise ValueError("no release line or title")
    hour, minute, half, month, day, year = release.groups()
    half = half.upper()
    tables = {}
    for name, values in (("Table 1.", TABLE1_VALUES), ("Table 2.", TABLE2_VALUES)):
        text = [page for page in pages if page.lstrip().startswith(name)]
        if len(text) != 1:
            raise ValueError(f"{name} is on {len(text)} pages")
        tables[name] = _value_rows(text[0], values)
    return Pdf(f"{title.group(2)}-{_MONTH_NAMES.index(title.group(1).lower()) + 1:02d}",
               date(int(year), _MONTH_NAMES.index(month.lower()) + 1, int(day)),
               time(int(hour) % 12 + (12 if half == "P" else 0), int(minute)),
               tables["Table 1."], tables["Table 2."])


def twin_tokens(twin: Twin) -> tuple[list[list[str]], list[list[str]]]:
    """The twin's tables as the PDF prints them (Table 1's second column is a percent)."""
    one = [[printed(cell, index == 1) for index, cell in enumerate(row.cells)] for row in twin.table1]
    two = [[printed(cell, True) for cell in row.cells] for row in twin.table2]
    return one, two


def disagreement(twin: Twin, pdf: Pdf) -> str | None:
    """None when the PDF prints the twin's numbers row by row, else where they first differ."""
    one, two = twin_tokens(twin)
    for name, mine, theirs, rows in (("table1", one, pdf.table1, twin.table1),
                                     ("table2", two, pdf.table2, twin.table2)):
        if len(mine) != len(theirs):
            return f"{name}_rows:{len(mine)}!={len(theirs)}"
        for row, tokens, run in zip(rows, mine, theirs, strict=True):
            if "".join(tokens) != run:
                return f"{name}:{row.naics}"
    return None


def print_tokens(twin: Twin, pdf: Pdf) -> tuple[list[list[str]], list[list[str]]] | None:
    """The numbers ``pdf`` prints, row by row in the twin's layout: the twin's own where the PDF
    prints them, else each row's one reading; None when a row is missing or reads two ways."""
    out = []
    for mine, theirs, values in zip(twin_tokens(twin), (pdf.table1, pdf.table2),
                                    (TABLE1_VALUES, TABLE2_VALUES), strict=True):
        if len(mine) != len(theirs):
            return None
        rows = []
        for tokens, run in zip(mine, theirs, strict=True):
            if "".join(tokens) == run:
                rows.append(tokens)
                continue
            readings = split(run, values)
            if len(readings) != 1:
                return None
            rows.append(readings[0])
        out.append(rows)
    return out[0], out[1]


def same_numbers(a: Pdf, b: Pdf) -> bool:
    return a.table1 == b.table1 and a.table2 == b.table2


# --- release days --------------------------------------------------------------------------

def release_days(path: Path) -> set[date]:
    """Every release day ``MARTSreleasedates.xlsx`` lists: a row per year, a column per release
    month, a cell per day ("14", "14**" for a release the 2018-19 or 2025 shutdown delayed,
    "1**,18**" for two releases in a month, "N/A" for none)."""
    sheet = _sheet(path, "Sheet1")
    header = next(i for i, row in enumerate(sheet) if _text(row[1]).strip() == "Jan")
    days = set()
    for row in sheet[header + 1:]:
        if not isinstance(row[0], (int, float)):
            break
        for month, cell in enumerate(row[1:13], start=1):
            for part in re.findall(r"\d+", _text(cell)):
                days.add(date(int(row[0]), month, int(part)))
    if not days:
        raise ValueError("no release days")
    return days
