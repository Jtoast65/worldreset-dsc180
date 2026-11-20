"""The HICP cells a release prints, in every table it prints, for every month its tables show.

An HICP release prints two tables (the 2017 flashes only the first):

- the euro area aggregates: "Euro area annual inflation and its components" (flash) or "Euro area
  inflation rate(s) (%), selected aggregates" (final), one row per aggregate;
- the areas: "Inflation rates (%) measured by the HICP", one row per area (euro area, EU) or
  country, all-items.

Each shows the annual rate for several months, then the monthly rate of its reference month: the
header names the months of its columns, and a month named twice is the annual rate first and
the monthly rate second. A value may carry flags (``1.7e`` estimate, ``2.1r`` revised: the
earlier print of that month revised at this release, ``p`` provisional); ``:`` (not available)
and ``c`` (confidential) are printed-absent cells, kept as ``(None, ":")``: the release says it
does not publish them. HTML era (from 2024-02-20): the tables of the page. PDF era: the same tables in the PDF's
text layer, one line a row (the aggregates rows start with their weight in per mille).

A cell is ``(geo, coicop, unit, month) -> (value, flags)``; unit is RCH_A or RCH_M. A table is
read whole or not at all: a row that does not fit its header, a line naming an area or aggregate
that does not read as a row, or an area or aggregate this module does not know, raises.
"""

from __future__ import annotations

import re

Printed = dict[tuple[str, str, str, str], tuple[float | None, str]]
_MONTH_ABBREVIATIONS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                        "nov", "dec")
# Row labels of the euro area aggregates, lower case with no space after a colon; a PDF marks
# the sub-rows of "All-items excluding:" and "Food, alcohol & tobacco" with ">".
_AGGREGATES = {
    "all-items hicp": "CP00",
    "all-items excluding:energy": "TOT_X_NRG", "> energy": "TOT_X_NRG",
    "energy, unprocessed food": "TOT_X_NRG_FOOD_NP", "> energy, unprocessed food": "TOT_X_NRG_FOOD_NP",
    "energy, food, alcohol & tobacco": "TOT_X_NRG_FOOD",
    "> energy, food, alcohol & tobacco": "TOT_X_NRG_FOOD",
    "food, alcohol & tobacco": "FOOD",
    "processed food, alcohol & tobacco": "FOOD_P", "> processed food, alcohol & tobacco": "FOOD_P",
    "unprocessed food": "FOOD_NP", "> unprocessed food": "FOOD_NP",
    "energy": "NRG",
    "non-energy industrial goods": "IGD_NNRG",
    "services": "SERV",
}
_AGGREGATES_CODES = frozenset(_AGGREGATES.values())
# Rows of the finals' aggregates table outside the ten (all-items excluding these).
_OTHER_AGGREGATES = frozenset({"energy, seasonal food", "> energy, seasonal food", "tobacco",
                               "> tobacco"})
# The areas and countries the tables name, as Eurostat writes them over the years.
GEOS = {
    "euro area": "EA", "eu": "EU", "belgium": "BE", "bulgaria": "BG", "czechia": "CZ",
    "czech republic": "CZ", "denmark": "DK", "germany": "DE", "estonia": "EE", "ireland": "IE",
    "greece": "EL", "spain": "ES", "france": "FR", "croatia": "HR", "italy": "IT", "cyprus": "CY",
    "latvia": "LV", "lithuania": "LT", "luxembourg": "LU", "hungary": "HU", "malta": "MT",
    "netherlands": "NL", "austria": "AT", "poland": "PL", "portugal": "PT", "romania": "RO",
    "slovenia": "SI", "slovakia": "SK", "finland": "FI", "sweden": "SE", "united kingdom": "UK",
    "iceland": "IS", "norway": "NO", "switzerland": "CH", "north macedonia": "MK",
    "montenegro": "ME", "serbia": "RS", "albania": "AL", "türkiye": "TR", "turkey": "TR",
    "united states": "US", "kosovo": "XK",
}
_TOKEN = r"(?:-?\d+(?:\.\d+)?[a-z]*|:|c)"
_VALUE = re.compile(r"^(-?\d+(?:\.\d+)?)\s*([a-z]*)$")
_PDF_TABLES = (
    (re.compile(r"inflation rates \(%\) measured by (?:the )?hicp", re.IGNORECASE), "areas"),
    (re.compile(r"euro area (?:annual inflation and its components|inflation rates? \(%\),? "
                r"selected aggregates)", re.IGNORECASE), "aggregates"),
)
_PDF_ROW = re.compile(r"^(?P<label>>?\s*[A-Za-z][^0-9:]*?)\s+(?P<values>(?:" + _TOKEN + r"\s*)+)$")
_PDF_VALUES = re.compile(r"^(?:" + _TOKEN + r"\s*)+$")


def table_cells(tables: list[list[list[str]]]) -> Printed:
    """Every cell of an HTML-era release's two tables (other tables are passed over)."""
    cells: Printed = {}
    for table in tables:
        kind = _kind(table[0][0])
        if kind is None:
            continue
        header = next((number for number, row in enumerate(table)
                       if sum(_month(cell) is not None for cell in row) >= 2), None)
        if header is None:
            raise ValueError(f"release table without a month header: {table[0][0]!r}")
        columns = _columns([(index, _month(cell)) for index, cell in enumerate(table[header])])
        for row in table[header + 1:]:
            if len(row) == 1:
                continue                          # a footnote: "e estimate Source dataset: ..."
            key = _row_key(kind, _label(row[0]))
            if key is None:
                continue
            if len(row) != len(table[header]):
                raise ValueError(f"release table row does not fit its header: {row!r}")
            for index, month, unit in columns:
                cell = _cell(row[index])
                if cell is not None:
                    cells[(*key, unit, month)] = cell
    return cells


def pdf_cells(text: str) -> Printed:
    """Every cell of a PDF-era release's tables; ValueError when it prints neither."""
    lines = _rows_joined([_joined(line) for line in text.split("\n")])
    cells: Printed = {}
    found = False
    for title, kind in _PDF_TABLES:
        start = next((number for number, line in enumerate(lines) if title.search(line)), None)
        if start is not None:
            found = True
            cells |= _pdf_table(lines[start + 1:], kind)
    if not found:
        raise ValueError("no HICP table")
    return cells


def _pdf_table(lines: list[str], kind: str) -> Printed:
    """One PDF table from the line after its title: the header lines name the months, then one
    line a row (an aggregates row starts with its weight) until the first line that is neither a
    row nor a group heading ("All-items excluding:")."""
    named: list[str | None] = []
    cells: Printed = {}
    rows = 0
    for line in lines:
        header = [_month(f"{name} {year[-2:]}") for name, year in _PDF_MONTH.findall(line)]
        if not rows and header:
            named += header               # the header can run over two lines ("... Aug 17", "Aug 17")
            continue
        months = list(enumerate(named))
        found = _PDF_ROW.match(line)
        if found is None:
            if rows and line.endswith(":"):
                continue
            if _names_a_row(line):
                # A row the pattern cannot read ("Hungary (1) ...", "2.4 p"): ending the table
                # here would drop it and every row after it.
                raise ValueError(f"release table row not read: {line!r}")
            if rows:
                break
            continue
        key = _row_key(kind, _label(found.group("label")))
        if key is None:
            continue
        values = found.group("values").split()[1 if kind == "aggregates" else 0:]
        if not months or len(values) != len(months):
            raise ValueError(f"release table row does not fit its header: {line!r}")
        rows += 1
        for index, month, unit in _columns(months):
            cell = _cell(values[index])
            if cell is not None:
                cells[(*key, unit, month)] = cell
    # A table read whole: the aggregates table has all ten rows; the areas table's countries are
    # checked against those of its period by the Adapter, which knows the release and month.
    if kind == "aggregates" and len({key[1] for key in cells}) != len(_AGGREGATES_CODES):
        raise ValueError(f"aggregates table without all ten aggregates: {sorted({key[1] for key in cells})}")
    if not rows:
        raise ValueError(f"{kind} table without rows")
    return cells


def _cell(token: str) -> tuple[float | None, str] | None:
    """A printed value with its flags; ``:`` or ``c`` printed-absent; an empty cell None."""
    token = token.strip()
    if token in (":", "c"):
        return None, token
    value = _VALUE.match(token)
    return None if value is None else (float(value.group(1)), value.group(2))


def _names_a_row(line: str) -> bool:
    """Whether a line starts with an area or aggregate name followed by figures, as a row would
    (a table's title, "Euro area inflation rates (%), ...", has none)."""
    label = _label(line)
    names = [*GEOS, *_AGGREGATES, *_OTHER_AGGREGATES]
    return bool(re.search(r"\d|:", label[len(label.split(" ")[0]):])) and any(
        label.startswith((f"{name} ", f"{name}*", f"{name}(")) for name in names)


_PDF_MONTH = re.compile(r"\b(" + "|".join(_MONTH_ABBREVIATIONS) + r")[a-z]*\.?\s+(\d{4}|\d{2})\b",
                        re.IGNORECASE)


def _kind(heading: str) -> str | None:
    heading = heading.lower()
    if heading.startswith("euro area") and ("components" in heading or "aggregates" in heading):
        return "aggregates"
    if heading.startswith("inflation rates (%) measured by"):
        return "areas"
    return None


def _row_key(kind: str, label: str) -> tuple[str, str] | None:
    """(geo, coicop) of a row; None for an aggregate outside the ten; an unknown row raises."""
    if kind == "aggregates":
        if label in _OTHER_AGGREGATES:
            return None
        if label not in _AGGREGATES:
            raise ValueError(f"unknown aggregates row {label!r}")
        return "EA", _AGGREGATES[label]
    geo = GEOS.get(label.rstrip("*").strip())
    if geo is None:
        raise ValueError(f"unknown area row {label!r}")
    return geo, "CP00"


def _columns(months: list[tuple[int, str | None]]) -> list[tuple[int, str, str]]:
    """(position, month, unit) of each month column: a month named again is its monthly rate."""
    seen: set[str] = set()
    columns = []
    for index, month in months:
        if month is None:
            continue
        columns.append((index, month, "RCH_M" if month in seen else "RCH_A"))
        seen.add(month)
    return columns


def _label(cell: str) -> str:
    return re.sub(r"\s*:\s*", ":", " ".join(cell.lower().split()))


def _month(cell: str) -> str | None:
    """YYYY-MM of a header cell naming a month ("Jan 26", "Sept 25"), else None."""
    parts = cell.lower().split()
    if len(parts) != 2 or parts[0][:3] not in _MONTH_ABBREVIATIONS or not re.fullmatch(r"\d{2}", parts[1]):
        return None
    return f"20{parts[1]}-{_MONTH_ABBREVIATIONS.index(parts[0][:3]) + 1:02d}"


def _joined(line: str) -> str:
    """A PDF text line with the spaces its text layer puts inside numbers removed ("0. 2" and
    "0 .2" are 0.2, "- 0.5" is -0.5): every value in these tables has one decimal."""
    line = " ".join(line.split())
    line = re.sub(r"(\d)\.\s(\d)(?!\d)", r"\1.\2", re.sub(r"(\d)\s\.(\d)", r"\1.\2", line))
    return re.sub(r"(?<![\d.])-\s(?=\d)", "-", line)


def _rows_joined(lines: list[str]) -> list[str]:
    """A row the text layer split is one line again: its label and, after blank lines, its values
    ("Czechia", "", "2.5 2.4 ..."), or a label running over two lines ("> processed food,
    alcohol &", "tobacco 145.4 ...")."""
    out: list[str] = []
    for line in lines:
        if not line:
            continue
        label_only = out and re.fullmatch(r">?\s*[A-Za-z][A-Za-z ,&*'-]*", out[-1])
        if label_only and (_PDF_VALUES.match(line) or out[-1].endswith(("&", ","))):
            out[-1] = f"{out[-1]} {line}"
        else:
            out.append(line)
    return out
