"""Read the Excel files of EIA's data browser (``dnav/pet/hist_xls/*.xls``, ``pswrgvwall.xls``).

Each file is a legacy ``.xls`` workbook: a ``Contents`` sheet naming the ``Release Date`` and,
per data sheet, its frequency and the ``Latest Data for`` date, then sheets ``Data 1``,
``Data 2`` ... whose row 2 holds the series keys (``Sourcekey``), row 3 the series names and every
later row a date and one value per series (an empty cell: no value printed).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import xlrd
from xlrd.compdoc import CompDocError


@dataclass(frozen=True)
class Series:
    key: str                                   # EIA's series id, e.g. RWTC
    name: str                                  # its printed name, with the unit in parentheses
    sheet: str
    points: tuple[tuple[date, str | None], ...]   # (date, printed value or None), in date order


@dataclass(frozen=True)
class Workbook:
    release_date: date
    next_release_date: date | None
    latest: dict[str, date]                    # data sheet -> its "Latest Data for" date
    series: tuple[Series, ...]


def _us_date(text: str) -> date:
    month, day, year = (int(part) for part in str(text).strip().split("/"))
    return date(year, month, day)


def printed(value: float) -> str:
    """A cell's number as text: the shortest form that reads back as the stored float (EIA prints
    at most three or four decimals, so this is the printed value without trailing zeros)."""
    text = repr(float(value))
    return text.removesuffix(".0")


def read_workbook(path: Path) -> Workbook:
    """The release dates and every series of one data browser workbook.

    Raises ValueError when the file is not a readable workbook or the layout is not the one
    above, so an unreadable copy or a changed layout is a Gap.
    """
    try:
        book = xlrd.open_workbook(str(path), on_demand=True)
    except (xlrd.XLRDError, CompDocError, IndexError, struct.error) as error:
        # What xlrd raises on a file that is not a whole .xls: an archived copy of zero bytes
        # (Wayback's 20221101090404 copy of pswrgvwall.xls) or one cut off midway.
        raise ValueError(f"unreadable workbook: {type(error).__name__}: {error}") from error
    if "Contents" not in book.sheet_names():
        raise ValueError("no Contents sheet")
    contents = book.sheet_by_name("Contents")
    release = following = None
    latest: dict[str, date] = {}
    for r in range(contents.nrows):
        row = [str(cell).strip() for cell in contents.row_values(r)]
        if len(row) > 2 and row[1] == "Release Date:":
            release = _us_date(row[2])
        elif len(row) > 2 and row[1] == "Next Release Date:" and row[2]:
            following = _us_date(row[2])
        elif len(row) > 5 and row[1].startswith("Data ") and row[5]:
            latest[row[1]] = _us_date(row[5])
    if release is None:
        raise ValueError("no Release Date on the Contents sheet")
    if not latest:
        raise ValueError("no Latest Data dates on the Contents sheet")
    series: list[Series] = []
    for name in book.sheet_names():
        if not name.startswith("Data "):
            continue
        sheet = book.sheet_by_name(name)
        if sheet.nrows < 3 or str(sheet.cell_value(1, 0)).strip() != "Sourcekey" \
                or str(sheet.cell_value(2, 0)).strip() != "Date":
            raise ValueError(f"sheet {name} has no Sourcekey and Date rows")
        keys, names = sheet.row_values(1), sheet.row_values(2)
        columns: list[list[tuple[date, str | None]]] = [[] for _ in range(sheet.ncols)]
        for r in range(3, sheet.nrows):
            stamp = sheet.cell_value(r, 0)
            if stamp == "":
                continue
            day = xlrd.xldate.xldate_as_datetime(stamp, book.datemode).date()
            for c in range(1, sheet.ncols):
                value = sheet.cell_value(r, c)
                columns[c].append((day, None if value == "" else printed(value)))
        for c in range(1, sheet.ncols):
            if str(keys[c]).strip():
                series.append(Series(str(keys[c]).strip(), " ".join(str(names[c]).split()), name,
                                     tuple(sorted(columns[c]))))
    book.release_resources()
    return Workbook(release, following, latest, tuple(series))


def unit_of(name: str) -> str | None:
    """The unit in a series name's last parentheses, lower-cased: "... (Dollars per Gallon)"."""
    if name.endswith(")") and "(" in name:
        return name[name.rindex("(") + 1:-1].strip().lower()
    return None

