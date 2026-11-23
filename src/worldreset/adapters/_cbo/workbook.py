"""Read CBO projection workbooks: every sheet gives its printed values, or a TemplateError.

Only cached values are read (``data_only``); a formula without one is no value. Footnote letters
are superscript runs of the cell's rich text ("Off-budget" + "a") and are dropped. Two layouts:

- **Data sheets** of the economic file ("1. Quarterly", "2. Calendar Year", "3. Fiscal Year"):
  one header row of periods (2017Q1 or 2017) with a "Units" (2020-07: "Unit") column; each variable's label sits on
  its first row and the rows under it with values and a unit but no label are more measures of
  the same variable ("Real GDP | Billions of 2009 dollars", then "| Percentage change, annual
  rate"). The sheet's note says "Forecast values are shaded": a value is projected when its cell
  is shaded, actual when not.
- **Tables** (every sheet of the budget file, the economic file's report tables): a title cell
  ("Table 1-1." or "Supplement to Table 1-4. ..."), header rows that end in a row of periods
  (fiscal years, "2020–2024" spans also built from "2021-" over "2025", quarters "Q4 2023"), the
  unit above that row or as a line in the value columns ("In Billions of Dollars"), then lines.
  A line's depth is its label's column plus its indent: real sheets nest by column (2017-2018:
  section in A, line in B, "Total" in C, "On-budget" in D) or by indent (2019 on). A label
  without values heads the lines below it; a value-less text in the value columns is a unit line
  or a banner over the lines below. A column is actual when its header says "Actual".

Anything else fails closed: a value under a column that is no period, a number without a label,
a text value other than the ones CBO prints for "no number" (``ABSENT``), a unit-like label that
is no known unit, two values with one key, values after the notes. The caller turns the error
into a Gap for that sheet.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import openpyxl
from openpyxl.cell.rich_text import CellRichText

from worldreset.core.models import require_utc


class TemplateError(ValueError):
    """The sheet does not have a layout this module reads."""


class LayoutNotRead(TemplateError):
    """A layout left out on purpose: a table whose columns are not all periods ("Change",
    "Percentage change", the years down the rows)."""


@dataclass(frozen=True)
class Row:
    """One printed value."""
    table: str            # the sheet's table: "1-1", "1-4 supplement", "quarterly", ...
    table_title: str
    section: str          # the headings above the line, "Revenues / Total"; "" at the top
    label: str
    unit: str
    period: str           # "2020", "2020-2024", "2017Q1"
    column: str           # the column's header as printed: "Actual, 2018", "Total 2020–2024"
    actual: bool          # the workbook marks the value as history, not a projection
    value: float

    def key(self) -> tuple[str, str, str, str, str]:
        return (self.table, self.section, self.label, self.unit, self.period)


# Text a value cell holds instead of a number: CBO's "not applicable", "between -$500 million and
# $500 million" (or between -0.05 and 0.05 percent), and separator rules. None is a value.
ABSENT = re.compile(r"^(?:n\.a\.?|\*+|[-–—_=]+|\.+)$", re.IGNORECASE)
# The cell under the first paragraph that is the report's address and nothing else; a sentence
# on the same sheet can cite another report ("... (www.cbo.gov/publication/55580)").
_PUBLICATION = re.compile(r"(?:https?://)?www\.cbo\.gov/publication/(\d+)/?")
_YEAR = r"((?:19|20)\d{2})"
_SINGLE = re.compile(r"^(?:(actual|estimated|projected),?\s*)?" + _YEAR + r"[a-z]?$", re.IGNORECASE)
_DASH = "[-–‒—−]"         # CBO types the span dash as a hyphen, an en dash or a figure dash
_SPAN = re.compile(r"^(?:(?:total|overall),?\s*)?" + _YEAR + r"\s*" + _DASH + r"\s*" + _YEAR + r"[a-z]?$",
                   re.IGNORECASE)
_START = re.compile(r"^" + _YEAR + r"\s*" + _DASH + r"$")
_QUARTER = re.compile(r"^(?:Q([1-4])\s*" + _YEAR + r"|" + _YEAR + r"\s*Q([1-4]))$", re.IGNORECASE)
_TITLE = re.compile(r"^(?:Supplement to |Supplemental |Supp\.? |Summary )?(?:Table|Box)\b", re.IGNORECASE)
_STOP = re.compile(r"^(?:Sources?|Notes?|Back to Table of Contents)\b", re.IGNORECASE)
# The units CBO prints, as a line or a label ("In Billions of Dollars", "As a percentage of GDP",
# "(Billions of dollars)") and inside a label's last parentheses ("(Percent)").
_UNITS = {
    r"(?:in )?trillions of dollars": "trillions of dollars",
    r"(?:in )?bill?i?ons of dollars": "billions of dollars",      # "Billons of Dollars" in 2021-2025
    r"(?:in )?millions of dollars": "millions of dollars",
    r"(?:as a )?percentage of (?:gross domestic product|gdp)": "percentage of GDP",
    r"percent(?:age)?": "percent",
}
# How a unit line in the label column starts ("In Billions of Dollars", "As a Percentage of GDP");
# a heading can carry a unit word elsewhere ("At 30 percent rate").
_UNIT_LINE = re.compile(r"^(?:In|As an?)\s", re.IGNORECASE)
# The last word of a label CBO wrapped onto the next row ("(As Amended), Including").
_UNFINISHED = re.compile(r"(?:\b(?:and|or|of|the|to|for|in|on|by|with|from|including|excluding)|[,–-])$",
                         re.IGNORECASE)
_UNIT_WORDS = re.compile(r"\b(?:dollars|trillions?|billions?|millions?|thousands?|percent(?:age)?s?)\b",
                         re.IGNORECASE)


def open_book(data: bytes) -> Any:
    """The workbook's cached values (never its formulas), with rich text kept so that footnote
    letters, which CBO sets as superscript runs ("Off-budget" + "a"), can be told from labels."""
    return openpyxl.load_workbook(io.BytesIO(data), data_only=True, rich_text=True)


def text(value: Any) -> str:
    """A cell's text without its superscript runs, whitespace collapsed; "" for a non-text cell."""
    if isinstance(value, CellRichText):
        value = "".join(part if isinstance(part, str) else
                        ("" if part.font is not None and part.font.vertAlign == "superscript" else part.text)
                        for part in value)
    return " ".join(value.split()) if isinstance(value, str) else ""


def publication_id(texts: list[str]) -> int:
    """The report the file supplements: the one ``cbo.gov/publication/<id>`` its first sheet's
    ``texts`` (``first_sheet_texts``) name. Later sheets can carry another file's stale header,
    so only the first sheet counts."""
    found = [int(match[1]) for cell in texts if (match := _PUBLICATION.fullmatch(cell))]
    if len(found) != 1:
        raise TemplateError(f"first sheet has {len(found)} cells naming a publication, not one")
    return found[0]


def saved_at(data: bytes) -> datetime | None:
    """When the workbook was last saved, as its own properties say (``dcterms:modified`` in
    ``docProps/core.xml``, a UTC time), or None when it says nothing. It travels inside the
    bytes, so a server that re-stamps the file (CBO's 2018 site migration gave the April 2018
    files a Last-Modified of July) leaves it as written."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if "docProps/core.xml" not in archive.namelist():
            return None
        core = archive.read("docProps/core.xml").decode()
    found = re.search(r"<dcterms:modified[^>]*>([^<]+)</dcterms:modified>", core)
    if found is None:
        return None
    return require_utc(datetime.fromisoformat(found[1].strip()), "dcterms:modified")


def visible_sheets(book: Any) -> list[Any]:
    """The sheets a reader of the file sees. Hidden ones are left-overs: 51118-2019-08 hides five
    tables of the May 2019 file (their headers name that report), 51118-2023-02 hides an older
    copy of Tables 1-1 to 1-5 in front of its Contents."""
    return [sheet for sheet in book.worksheets if sheet.sheet_state == "visible"]


def first_sheet_texts(book: Any) -> list[str]:
    """The text cells of the first visible sheet ("Contents", "Content" in 51118-2018-04): the
    only sheet whose notes are CBO's notes on the file (a table's footnote can say "corrected"
    too)."""
    return [found for row in visible_sheets(book)[0].iter_rows() for cell in row if (found := text(cell.value))]


def unit_of(phrase: str) -> str | None:
    """The unit a whole phrase names ("In Billions of Dollars", "(Percent)"), or None."""
    bare = phrase.strip().strip("()").strip().lower()
    return next((unit for pattern, unit in _UNITS.items() if re.fullmatch(pattern, bare)), None)


# --- sheets ----------------------------------------------------------------------------------

DATA_SHEETS = {"quarterly", "calendar year", "fiscal year"}


def table_key(title: str) -> str | None:
    """The table a sheet holds, from its name: "Table 1-4, Supplement" -> "1-4 supplement",
    "Table 1-1, adj" -> "1-1 adjusted", "Supp. Table 2" -> "supplemental 2", "2. Calendar Year" ->
    "calendar year"; None for a sheet that is no table."""
    name = " ".join(title.replace("–", "-").split()).lower()
    if (data := re.fullmatch(r"(?:\d+\.\s*)?(quarterly|calendar year|fiscal year)", name)) is not None:
        return data[1]
    if (table := re.fullmatch(r"table (\d+-\d+|[a-z]-\d+|\d+)(?:,? (supplement|adj(?:usted)?|unadj(?:usted)?))?",
                              name)) is not None:
        number = table[1].upper() if table[1][0].isalpha() else table[1]
        variant = {"adj": "adjusted", "unadj": "unadjusted"}.get(table[2], table[2])
        return f"{number} {variant}" if variant else number
    if (other := re.fullmatch(r"(summary|supp\.?|supplemental) table(?: (\d+(?:-\d+)?))?", name)) is not None:
        kind = "summary" if other[1] == "summary" else "supplemental"
        return f"{kind} {other[2]}" if other[2] else kind
    if (box := re.fullmatch(r"box (\d+-\d+) table|box table (\d+-\d+)", name)) is not None:
        return f"box {box[1] or box[2]}"
    return None


def read_sheet(sheet: Any, key: str) -> list[Row]:
    """The values of one sheet, by its layout; raises TemplateError."""
    rows = _data_sheet(sheet, key) if key in DATA_SHEETS else _table(sheet, key)
    if not rows:
        raise TemplateError("no values")
    seen: set[tuple[str, ...]] = set()
    for row in rows:
        if row.key() in seen:
            raise TemplateError(f"two values share the key {' | '.join(row.key())}")
        seen.add(row.key())
    return rows


# --- the grid --------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Cell:
    column: int
    value: float | str
    depth: int             # column plus indent: how deep a label nests
    raw: str               # the text as stored, to see a label wrapped onto the next row
    shaded: bool


def _grid(sheet: Any) -> list[tuple[int, list[_Cell]]]:
    """The sheet's non-empty cells, row by row."""
    grid = []
    for number, cells in enumerate(sheet.iter_rows(), start=1):
        found = []
        for column, cell in enumerate(cells):
            value = cell.value
            if isinstance(value, bool):
                raise TemplateError(f"a boolean cell at row {number}")
            if isinstance(value, (int, float)):
                # A formula's cached result carries binary noise (163.98000000000002 in one copy,
                # 163.98 in the next): 12 significant digits keep every printed digit and drop it.
                found.append(_Cell(column, float(f"{value:.12g}"), column, "", _shaded(cell)))
            elif printed := text(value):
                raw = value if isinstance(value, str) else "".join(str(part) for part in value)
                indent = int(cell.alignment.indent) + (len(raw) - len(raw.lstrip(" "))) // 2
                found.append(_Cell(column, printed, column + indent, raw, _shaded(cell)))
        if found:
            grid.append((number, found))
    return grid


def _shaded(cell: Any) -> bool:
    return cell.fill.fill_type == "solid"


# --- tables ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Column:
    period: str
    printed: str
    actual: bool


@dataclass(frozen=True)
class _Entry:
    """A label above the current row: a heading (no values) or a line that heads deeper ones."""
    depth: int
    label: str
    unit: str | None       # the unit a heading names in its parentheses ("Interest rates (percent)")
    heading: bool
    row: int
    printed: str           # the label as printed, unit included


def _table(sheet: Any, key: str) -> list[Row]:
    grid = _grid(sheet)
    title_at, title = _title(grid)
    period_at, columns = _columns(grid, title_at)
    first_value, last_value = min(columns), max(columns)
    units = dict.fromkeys(columns, _header_unit(grid, title_at, period_at))
    stack: list[_Entry] = []
    banner: str | None = None
    banner_at = -1
    rows: list[Row] = []
    body = [(number, cells) for number, cells in grid if number > period_at]
    # The last line with values (whether it is a total, and the labels above it), and the first
    # row of the block of rows a blank row ended: what a total after a blank row sums.
    last: tuple[bool, list[_Entry]] | None = None
    block = ended = period_at + 1
    for index, (number, cells) in enumerate(body):
        # A line with values heads the deeper lines right under it ("Deficit" over "On-budget"),
        # never across a blank or a rule row ("Outlays", a rule, then "Deficit" one column right
        # in Summary Table 1).
        after_blank = index > 0 and number != body[index - 1][0] + 1
        if after_blank:
            stack = [entry for entry in stack if entry.heading]
            block, ended = number, block
        labels = [cell for cell in cells if cell.column < first_value]
        # A stray text right of the table (2019-08 Table 3-3 holds an old file's title in S16)
        # is no part of it; a number there is refused below.
        values = [cell for cell in cells if first_value <= cell.column <= last_value
                  or (cell.column > last_value and isinstance(cell.value, float))]
        if labels and isinstance(labels[0].value, str) and _STOP.match(labels[0].value):
            if any(isinstance(cell.value, float) for _, later in body[index:] for cell in later):
                raise TemplateError(f"values after the notes at row {number}")
            break
        numbers = [cell for cell in values if isinstance(cell.value, float)]
        texts = [cell for cell in values if isinstance(cell.value, str) and not ABSENT.match(cell.value)]
        if any(cell.column not in columns for cell in numbers):    # "IIJA+BSCA | Other" under one year
            raise LayoutNotRead(f"values under columns that are no period at row {number}")
        if len(labels) > 1 or any(isinstance(cell.value, float) for cell in labels):
            raise TemplateError(f"more than one label or a number among the labels at row {number}")
        if not labels:
            if len(numbers) == 1 and not texts and len(columns) > 2:
                continue       # one number alone on its row is a check cell (0.003 in 2024-02's Table 1-4)
            if numbers:
                raise TemplateError(f"values without a label at row {number}")
            if texts:          # a unit line or a banner in the value columns
                line = _value_line(texts, columns, units, number)
                if line is not None:
                    banner = f"{banner} {line}" if banner_at == index - 1 and banner else line
                    banner_at = index
                stack = []
            else:              # a rule row ("_____")
                stack = [entry for entry in stack if entry.heading]
            continue
        if texts:
            raise TemplateError(f"text {texts[0].value!r} in the value columns at row {number}")
        label = labels[0]
        name = str(label.value)
        as_unit = unit_of(name)
        if as_unit is not None and not numbers:          # "In Billions of Dollars"
            units, stack = dict.fromkeys(columns, as_unit), []
            continue
        if as_unit is None and not numbers and _UNIT_LINE.match(name) and _UNIT_WORDS.search(name):
            # Worded like a unit line ("In Percent of GDP") but no unit this module knows: as a
            # heading, the lines under it would keep the unit above.
            raise TemplateError(f"unknown unit line {name!r} at row {number}")
        if as_unit is not None:            # "In billions of dollars" under its line's name
            if not stack:
                raise TemplateError(f"unit {name!r} with no line above it at row {number}")
            line, line_unit, parents = stack[-1].label, as_unit, stack[:-1]
        else:
            # CBO wraps a long label onto the next rows ("Debt Held by the Public" over "at the
            # End of the Year", "Ground Transportation Programs" over "Not Subject to" over
            # "Annual Obligation Limitations", "Caps in the Budget Control Act" over an indented
            # "(As Amended), Including" over "Automatic Reductions to the Caps"): a label without
            # values right above one of the same depth, or one that starts in lower case or with
            # a parenthesis, or one that ends in a word no heading ends in ("Including", "of"),
            # is its first part, unless it ends with a colon ("Memorandum:"). Depth alone does
            # not tell a deeper wrapped row from a deeper line: "Federal share of federal
            # employees'" over an indented "retirement" heads "Social Security" at that indent.
            depth = label.depth
            above = stack[-1] if stack else None
            if (above is not None and above.heading and above.row == number - 1
                    and not above.printed.endswith(":")
                    and (above.depth == depth or name[:1].islower() or name[:1] == "("
                         or _UNFINISHED.search(above.printed))):
                name, depth = f"{above.printed} {name}", above.depth
                stack = stack[:-1]
            line, line_unit = _label_unit(name)
            if not numbers:
                if name.endswith(":"):        # "Memorandum:" ends the banner's lines
                    banner = None
                # A "Total" heading heads the table's totals, never one program's.
                stack = [] if _is_total(line) else [entry for entry in stack if entry.depth < depth]
                stack.append(_Entry(depth, line, line_unit, True, number, name))
                continue
            if _is_total(line):
                stack, banner = _over_total(stack, banner, last, ended if after_blank else None)
            # A "Total" sums the lines above it at its own depth or one less (it sits one column
            # right of them), so only headings head it.
            parents = [entry for entry in stack if entry.depth < depth
                       and (entry.heading or not _is_total(line))]
        unit = line_unit or next((entry.unit for entry in reversed(parents) if entry.unit), None)
        section = " / ".join(([banner] if banner else []) + [entry.label for entry in parents])
        for cell in numbers:
            row_unit = unit or units[cell.column]
            if row_unit is None:
                raise TemplateError(f"no unit for row {number}")
            column = columns[cell.column]
            rows.append(Row(key, title, section, line, row_unit, column.period, column.printed,
                            column.actual, cell.value))
        last = (_is_total(line), parents)
        stack = [*parents, _Entry(depth if as_unit is None else label.depth, line, None, False, number, name)]
    return rows


def _over_total(stack: list[_Entry], banner: str | None, last: tuple[bool, list[_Entry]] | None,
                ended: int | None) -> tuple[list[_Entry], str | None]:
    """The headings and banner over a total line. Depth cannot tell which group a total sums,
    since CBO sets totals deeper than the lines they sum (in column D or E in 2017-2018, by
    indent later), so the group just above it ends first when:

    - the line before it was a total, which closed its own group ("Subtotal, nondefense" then
      "Subtotal, discretionary"; "Subtotal, net interest" then "Total change in outlays";
      "Offsetting Receipts" ... "Subtotal", a blank row, "Total Mandatory Outlays");
    - a blank row (``ended``: the first row of the block it ended) sets it off from a block
      that began with that group's heading ("Net Interest", "Debt service", a blank row, "Total
      Change in Outlays"), not from a block of one line ("Debt service" beside "Mandatory
      outlays", a blank row, "Total Change in Outlays" of "Changes in Outlays");
    - a blank row sets it off and no heading is open: the banner's lines ended ("Total
      Increase (-) or Decrease in the Deficit" after the lines under "Technical Changes").
    """
    if last is None:
        return stack, banner
    was_total, above = last
    group = next((entry for entry in reversed(above) if entry.heading), None)
    if group is not None and group in stack and (was_total or (ended is not None and group.row >= ended)):
        return stack[:stack.index(group)], banner
    if ended is not None and not stack:
        return stack, None
    return stack, banner


def _title(grid: list[tuple[int, list[_Cell]]]) -> tuple[int, str]:
    """The title cell's row and the title: the text after "Table 1-1." in that cell, else the
    next row's text. A sheet without a "Table" cell (51118-2023-02's "Table 1-4, Unadjusted" and
    supplemental tables) has its title on the row under the report's address."""
    for index, (number, cells) in enumerate(grid[:12]):
        first = cells[0]
        if isinstance(first.value, str) and _TITLE.match(first.value):
            rest = re.sub(r"^.*?(?:Table|Box)\s+[\w–-]+(?:\s+Table)?\.?\s*", "", first.value, count=1)
            if rest:
                return number, rest
            if index + 1 < len(grid) and isinstance(grid[index + 1][1][0].value, str):
                return grid[index + 1][0], str(grid[index + 1][1][0].value)
    for index, (number, cells) in enumerate(grid[:6]):
        if isinstance(cells[0].value, str) and _PUBLICATION.fullmatch(cells[0].value) and index + 1 < len(grid):
            title = grid[index + 1][1][0].value
            if isinstance(title, str) and unit_of(title) is None:
                return grid[index + 1][0], title
    raise TemplateError("no title cell")


def _columns(grid: list[tuple[int, list[_Cell]]], title_at: int) -> tuple[int, dict[int, _Column]]:
    """The last header row and each value column's period and header as printed. The periods can
    sit on two rows ("2027–2031" spans one row above the single years in 2026-02 Table 1-1)."""
    header = [(number, cells) for number, cells in grid if title_at < number <= title_at + 30]
    first_at = next((index for index, (_, cells) in enumerate(header)
                     if any(_period(cell.value) is not None for cell in cells)), None)
    if first_at is None:
        raise LayoutNotRead("no row of periods under the title")
    last_at = first_at
    while last_at + 1 < len(header) and all(_period(cell.value) is not None for cell in header[last_at + 1][1]):
        last_at += 1
    periods: dict[int, tuple[str, bool]] = {}
    for _, cells in header[first_at:last_at + 1]:
        for cell in cells:
            if (found := _period(cell.value)) is not None:
                if cell.column in periods:
                    raise TemplateError(f"two periods over column {cell.column}")
                periods[cell.column] = found
    if len(periods) < 2:
        raise LayoutNotRead("no row of periods under the title")
    first = min(periods)
    others = [cell for _, cells in header[first_at:last_at + 1] for cell in cells
              if cell.column > first and cell.column not in periods]
    if others:
        raise LayoutNotRead(f"column header {others[0].value!r} is no period")
    columns = {}
    for column, (period, actual) in sorted(periods.items()):
        printed = []
        for _, above in header[:last_at + 1]:
            over = next((cell for cell in above if cell.column == column), None)
            if over is not None and _period(over.value) is not None:
                printed.append(_printed(over))
            elif over is not None and (start := _start(over.value)) is not None:
                if "-" in period or "Q" in period:      # "2021-" over "2025": 2021-2025
                    raise TemplateError(f"a span start over {period!r}")
                period = f"{start}-{period}"
                printed.append(f"{start}–")
            else:
                heading = str(over.value) if over is not None else _group(above, column, first)
                if heading is None:
                    continue
                printed.append(heading)   # "Actual,"; "Total", "Annual average" over several columns
                # "Average annual growth" beside "Projected average annual growth" (51135-2026-02's
                # Table 2-3): in a header row where one heading says projected, the others are history.
                contrast = any(isinstance(cell.value, str) and "projected" in cell.value.lower()
                               for cell in above if cell.column >= first)
                actual = (actual or _says_actual(heading)
                          or (contrast and "projected" not in heading.lower()))
        columns[column] = _Column(period, re.sub(r"–\s+", "–", " ".join(printed)), actual)
    if len({column.period for column in columns.values()}) != len(columns):
        raise TemplateError("two columns with one period")
    return header[last_at][0], columns


def _period(value: float | str) -> tuple[str, bool] | None:
    """A header cell's period and whether it says actual: 2019, "Actual, 2018", "2020–2024",
    "Q4 2023"; None for anything else."""
    if isinstance(value, float):
        return (str(int(value)), False) if value.is_integer() and 1990 <= value <= 2060 else None
    if (single := _SINGLE.match(value)) is not None:
        return single[2], (single[1] or "").lower() == "actual"
    if (span := _SPAN.match(value)) is not None:
        return f"{span[1]}-{span[2]}", False
    if (quarter := _QUARTER.match(value)) is not None:
        return f"{quarter[2] or quarter[3]}Q{quarter[1] or quarter[4]}", False
    return None


def _start(value: float | str) -> str | None:
    """The first year of a span split over two rows: "2021-", or -2021 where Excel read "2021-"
    as a negative number."""
    if isinstance(value, float):
        return str(int(-value)) if value.is_integer() and -2060 <= value <= -1990 else None
    found = _START.match(value)
    return found[1] if found else None


def _says_actual(value: float | str) -> bool:
    return isinstance(value, str) and value.lower().rstrip(",") == "actual"


def _group(above: list[_Cell], column: int, first: int) -> str | None:
    """The header text of a header row that heads a group of columns from its own column
    rightwards ("Total" over both span columns), nearest to the left of ``column``."""
    left = [cell for cell in above if first <= cell.column < column and isinstance(cell.value, str)]
    if not left:
        return None
    nearest = max(left, key=lambda cell: cell.column)
    if _says_actual(nearest.value) or _start(nearest.value) is not None or _period(nearest.value):
        return None
    return str(nearest.value)


def _printed(cell: _Cell) -> str:
    return str(int(cell.value)) if isinstance(cell.value, float) else cell.value


def _header_unit(grid: list[tuple[int, list[_Cell]]], title_at: int, period_at: int) -> str | None:
    """The unit printed between the title and the row of periods ("Billions of Dollars"), if any."""
    found = {unit for number, cells in grid if title_at < number < period_at for cell in cells
             if isinstance(cell.value, str) and (unit := unit_of(cell.value)) is not None}
    if len(found) > 1:
        raise TemplateError(f"the header names units {sorted(found)}")
    return found.pop() if found else None


def _value_line(texts: list[_Cell], columns: dict[int, _Column], units: dict[int, str | None],
                number: int) -> str | None:
    """A text-only row in the value columns. Texts over several groups of columns are each
    group's unit, from their own column to the next one's ("Percentage change from previous
    quarter (annual rate)" over the quarters, "Percentage change from fourth quarter to fourth
    quarter" over the years: 2023-12's one table). A single text is a unit line when it names a
    unit ("In Billions of Dollars"), else a banner over the lines below it ("CBO's January 2020
    Baseline"), returned, whose last parentheses can name the unit ("Change from fourth quarter
    to fourth quarter (percent)")."""
    if len(texts) > 1:
        starts = [(cell.column, unit_of(str(cell.value)) or str(cell.value).lower()) for cell in texts]
        for column in columns:
            before = [unit for start, unit in starts if start <= column]
            units[column] = before[-1] if before else starts[0][1]
        return None
    line = str(texts[0].value)
    if (unit := unit_of(line)) is not None:
        units.update(dict.fromkeys(columns, unit))
        return None
    if _UNIT_WORDS.search(re.sub(r"\([^()]*\)", "", line)):
        # A unit line in words this module does not map ("In Percent of GDP") would otherwise
        # be a banner, and the lines under it would keep the unit above.
        raise TemplateError(f"unknown unit line {line!r} at row {number}")
    banner, unit = _label_unit(line)
    if unit is not None:
        units.update(dict.fromkeys(columns, unit))
    return banner


def _label_unit(label: str) -> tuple[str, str | None]:
    """A label and the unit in its last parentheses: "Average Interest Rate on Debt Held by the
    Public (Percent)" -> percent, "Payroll employment (average monthly change, in thousands)" ->
    as printed. A parenthesis without a unit word stays in the label."""
    found = re.match(r"^(.*?)\s*\(([^()]*)\)$", label)
    if found is None or not _UNIT_WORDS.search(found[2]):
        return label, None
    return found[1], unit_of(found[2]) or found[2].lower()


def _is_total(label: str) -> bool:
    return re.match(r"^(?:sub)?total\b", label, re.IGNORECASE) is not None


# --- economic data sheets --------------------------------------------------------------------

_SHADED_NOTE = re.compile(r"forecast values are shaded|projected values are shaded", re.IGNORECASE)


def _data_sheet(sheet: Any, key: str) -> list[Row]:
    grid = _grid(sheet)
    if not any(isinstance(cell.value, str) and _SHADED_NOTE.search(cell.value)
               for _, cells in grid for cell in cells):
        raise TemplateError("no note saying which values are projections")
    header_at, unit_column, periods = _data_header(grid, key)
    # The sheet's title is the last text above the header ("1. January 2017 Baseline
    # Forecast—Data Release (Quarterly)"), under the file's first paragraph and address.
    title = next((str(cells[0].value) for number, cells in reversed(grid)
                  if number < header_at and isinstance(cells[0].value, str)), "")
    stack: list[tuple[int, str]] = []
    previous: tuple[str, str] | None = None        # the last variable and its section
    rows = []
    for number, cells in grid:
        if number <= header_at:
            continue
        labels = [cell for cell in cells if cell.column < unit_column]
        units = [cell for cell in cells if cell.column == unit_column]
        numbers = [cell for cell in cells if cell.column > unit_column and isinstance(cell.value, float)]
        if labels and _STOP.match(str(labels[0].value)):
            break
        if any(cell.column > unit_column and isinstance(cell.value, str) and not ABSENT.match(cell.value)
               for cell in cells):
            raise TemplateError(f"text in the period columns at row {number}")
        if any(cell.column not in periods for cell in numbers):
            raise TemplateError(f"a value outside the period columns at row {number}")
        if len(labels) > 1:
            raise TemplateError(f"{len(labels)} labels at row {number}")
        if not numbers:
            if units:
                raise TemplateError(f"a unit without values at row {number}")
            if labels:
                stack = [entry for entry in stack if entry[0] < labels[0].depth] + [
                    (labels[0].depth, str(labels[0].value))]
            continue
        if not units or not isinstance(units[0].value, str):
            raise TemplateError(f"values without a unit at row {number}")
        if labels:
            stack = [entry for entry in stack if entry[0] < labels[0].depth]
            previous = (str(labels[0].value), " / ".join(text for _, text in stack))
        elif previous is None:
            raise TemplateError(f"values without a variable at row {number}")
        variable, section = previous
        rows += [Row(key, title, section, variable, str(units[0].value),
                     periods[cell.column], periods[cell.column], not cell.shaded, cell.value)
                 for cell in numbers]
    return rows


def _data_header(grid: list[tuple[int, list[_Cell]]], key: str) -> tuple[int, int, dict[int, str]]:
    """The header row, the Units column and each value column's period."""
    for index, (number, cells) in enumerate(grid[:30]):
        units = [cell.column for cell in cells if cell.value in ("Units", "Unit")]    # "Unit" in 2020-07
        if not units:
            continue
        unit_column = units[0]
        periods = {}
        for cell in cells:
            if cell.column <= unit_column:
                continue
            period = _period(str(int(cell.value)) if isinstance(cell.value, float) and cell.value.is_integer()
                             else str(cell.value))
            if period is None or ("Q" in period[0]) != (key == "quarterly") or "-" in period[0]:
                raise TemplateError(f"header {cell.value!r} is no {key} period")
            periods[cell.column] = period[0]
        return number, unit_column, periods
    raise TemplateError("no header row with a Units column")
