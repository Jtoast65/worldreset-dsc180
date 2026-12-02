"""The HTML tables of a JOLTS news release, one value per cell.

Each table is ``<table id="jolts_tableN">`` with a caption ("Table 1. Job openings levels and
rates by industry and region, seasonally adjusted"), a header of column groups ("Levels (in
thousands)", "Rates") over months ("Dec.<br />2024", the newest marked preliminary) or years (the
annual tables of a March release), and one row per industry, region or establishment size
class. A row's ``id`` nests under its parents' (``jolts_table1.r.2.1`` is "Total private" under
``jolts_table1.r.2``, "INDUSTRY"), but not in every table (the size-class tables nest "QUITS" under
"Total private"), so a row is named by the section heading above it and its own label, which
are unique within a table on every release of 2017-2026 (checked). Pages before 2020 give the cells no ``headers``, so columns are
read by position. "Change from" columns are differences BLS computes, not values: not read.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

_TABLE = re.compile(r'<table[^>]*\bid="jolts_table(\d+)"[^>]*>(.*?)</table>', re.DOTALL | re.IGNORECASE)
_CAPTION = re.compile(r"<caption>(.*?)</caption>", re.DOTALL | re.IGNORECASE)
_FOOTNOTE = re.compile(r'<span class="footnoteRefs">.*?</span>', re.DOTALL | re.IGNORECASE)
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.DOTALL | re.IGNORECASE)
_HEAD_CELL = re.compile(r"<th([^>]*)>(.*?)</th>", re.DOTALL | re.IGNORECASE)
_CELL = re.compile(r"<td([^>]*?)(?:/>|>(.*?)</td>)", re.DOTALL | re.IGNORECASE)
_MONTH = re.compile(r"^([A-Z][a-z]{2,4})\.? (\d{4})$")
_YEAR = re.compile(r"^(\d{4})$")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_NUMBER = re.compile(r"^-?\d[\d,]*(?:\.\d+)?$")


@dataclass(frozen=True)
class Cell:
    table: int
    caption: str            # without "Table N. " and footnote marks
    path: tuple[str, ...]   # the section heading above the row (if any) and the row's label
    group: str | None       # "Levels (in thousands)", "Rates", or None (annual tables)
    period: str             # "2025-12" or "2024"
    preliminary: bool
    printed: str            # the cell as printed


def _text(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", " ", _FOOTNOTE.sub("", fragment), flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def _attribute(attributes: str, name: str) -> str | None:
    found = re.search(rf'\b{name}="([^"]*)"', attributes, re.IGNORECASE)
    return found.group(1) if found else None


def period(header: str) -> str | None:
    """"Dec. 2024" -> "2024-12", "Sept. 2025" -> "2025-09", "2016" -> "2016"; None otherwise."""
    found = _MONTH.match(header)
    if found and found.group(1)[:3].lower() in _MONTHS:
        return f"{found.group(2)}-{_MONTHS.index(found.group(1)[:3].lower()) + 1:02d}"
    found = _YEAR.match(header)
    return found.group(1) if found else None


def _columns(head: str) -> list[tuple[str | None, str | None, bool]]:
    """(group, period, preliminary) for each data column, period None for a column not read."""
    rows = [_HEAD_CELL.findall(row) for row in _ROW.findall(head)]
    if not rows:
        raise ValueError("table has no header")
    groups: list[str | None] = []
    if len(rows) == 1:
        leaves = rows[0][1:]
        groups = [None] * len(leaves)
    else:
        for attributes, content in rows[0][1:]:
            groups += [_text(content)] * int(_attribute(attributes, "colspan") or 1)
        leaves = rows[1]
    if len(groups) != len(leaves):
        raise ValueError("table header groups and columns do not line up")
    columns = []
    for group, (_, content) in zip(groups, leaves, strict=True):
        label = _text(content)
        columns.append((group, period(label), "preliminary" in content.lower()
                        or label.endswith("(p)")))
    return columns


def cells(markup: str) -> list[Cell]:
    """Every value of every numbered table, in page order. A table whose rows do not have one
    cell per header column raises: the layout is not one this reads."""
    out: list[Cell] = []
    for number, body in _TABLE.findall(markup):
        caption_match = _CAPTION.search(body)
        if caption_match is None:
            raise ValueError(f"table {number} has no caption")
        caption = re.sub(r"^Table \d+\.\s*", "", _text(caption_match.group(1)))
        caption = re.sub(r"\(\d+\)", "", caption).strip()
        head = re.search(r"<thead>(.*?)</thead>", body, re.DOTALL | re.IGNORECASE)
        rows_part = re.search(r"<tbody>(.*?)</tbody>", body, re.DOTALL | re.IGNORECASE)
        if head is None or rows_part is None:
            raise ValueError(f"table {number} has no thead or tbody")
        columns = _columns(head.group(1))
        section: str | None = None
        for row in _ROW.findall(rows_part.group(1)):
            stub = _HEAD_CELL.search(row)
            if stub is None:
                continue
            label = _text(stub.group(2))
            values = _CELL.findall(row)
            if len(values) == 1 and _attribute(values[0][0], "colspan"):
                section = label     # a section heading ("INDUSTRY", "JOB OPENINGS", "QUITS")
                continue
            if len(values) != len(columns):
                raise ValueError(f"table {number} row {label!r}: {len(values)} cells "
                                 f"for {len(columns)} columns")
            path = (section, label) if section else (label,)
            for (group, when, preliminary), (_, content) in zip(columns, values, strict=True):
                if when is None:
                    continue
                out.append(Cell(int(number), caption, path, group, when, preliminary,
                                _text(content or "")))
    return out


def value(printed: str) -> float | None:
    """The printed number, or None for a mark ("-", "(4)") that is not one."""
    return float(printed.replace(",", "")) if _NUMBER.match(printed) else None
