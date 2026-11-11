"""A minimal reader for the RTDSM workbooks: the cell values of one sheet, as printed.

The Philadelphia Fed's workbooks carry document properties that openpyxl rejects (a date
where it expects a datetime in ``docProps/core.xml``), so the Adapter reads the sheet XML
itself. Only cell values are read: shared strings, inline strings, numbers and error cells
(``#N/A``), never formulas or styles.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
_REF = re.compile(r"([A-Z]+)(\d+)")


def _column(letters: str) -> int:
    index = 0
    for char in letters:
        index = index * 26 + ord(char) - 64
    return index - 1


def sheet_names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as book:
        root = ElementTree.fromstring(book.read("xl/workbook.xml"))
    return [sheet.get("name", "") for sheet in root.iterfind("m:sheets/m:sheet", NS)]


def read_sheet(path: Path, name: str | None = None) -> list[list[str | float | None]]:
    """Rows of the named sheet (the first when ``name`` is None), each a list of cell values:
    a float for a number, a str for text or an error such as ``#N/A``, None for an empty cell."""
    with zipfile.ZipFile(path) as book:
        workbook = ElementTree.fromstring(book.read("xl/workbook.xml"))
        sheets = list(workbook.iterfind("m:sheets/m:sheet", NS))
        chosen = sheets[0] if name is None else next(s for s in sheets if s.get("name") == name)
        rel_id = chosen.get(f"{{{NS['r']}}}id")
        rels = ElementTree.fromstring(book.read("xl/_rels/workbook.xml.rels"))
        target = next(rel.get("Target", "") for rel in rels.iter(PKG_REL) if rel.get("Id") == rel_id)
        target = target.lstrip("/")
        member = target if target.startswith("xl/") else f"xl/{target}"
        strings: list[str] = []
        if "xl/sharedStrings.xml" in book.namelist():
            shared = ElementTree.fromstring(book.read("xl/sharedStrings.xml"))
            strings = ["".join(t.text or "" for t in item.iter(f"{{{NS['m']}}}t"))
                       for item in shared.iterfind("m:si", NS)]
        sheet = ElementTree.fromstring(book.read(member))
    rows: list[list[str | float | None]] = []
    for row in sheet.iterfind("m:sheetData/m:row", NS):
        index = int(row.get("r", len(rows) + 1)) - 1
        while len(rows) < index:
            rows.append([])
        cells: list[str | float | None] = []
        for cell in row.iterfind("m:c", NS):
            match = _REF.fullmatch(cell.get("r", ""))
            position = _column(match.group(1)) if match else len(cells)
            while len(cells) < position:
                cells.append(None)
            kind = cell.get("t")
            value = cell.find("m:v", NS)
            text = None if value is None else value.text
            if kind == "s" and text is not None:
                cells.append(strings[int(text)])
            elif kind == "inlineStr":
                cells.append("".join(t.text or "" for t in cell.iter(f"{{{NS['m']}}}t")))
            elif kind in ("str", "e"):
                cells.append(text)
            elif text is None:
                cells.append(None)
            else:
                cells.append(float(text))
        rows.append(cells)
    return rows
