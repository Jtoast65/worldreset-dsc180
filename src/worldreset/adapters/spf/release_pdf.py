"""What one SPF release PDF prints: the tables found by title and read by their own headers.

The release ("spfq<q><yy>.pdf") prints the survey's medians in tables whose numbers change between
issues (Table Four is the decline probability in 2017 and the yield spreads from 2018), so a
table is found by its title and a row by its printed name. Every value is kept as printed
(``"25291"``, ``"N.A."``), with the decimals the check against the workbooks rounds to.

What is read, as cells keyed ``(measure, variable, target)``:

- Table One (levels), Table Three (price indicators) and the yield spreads: the median per
  column. The banner over each column says whether it is the printed ``ACTUAL`` (measure
  ``actual``) or a forecast (``level``). In 2025Q4 the shutdown left the jump-off quarter
  without data, and the release prints no ``ACTUAL`` over it: there it is a forecast.
- Table Two (growth): each column reads "Q4 2024 TO Q1 2025" or "2024 TO 2025" over three lines;
  the target is the to-period. Payrolls print two sub-rows, "(PERCENT CHANGE)" (``growth``) and
  "(AVG MONTHLY CHANGE)" (``avg_monthly_change``). The changes it prints for rates, inventories
  and net exports are not read.
- The probability of a decline in real GDP: ``MEDIAN PROBABILITY`` (``level``) and ``MEAN
  PROBABILITY`` (``mean``) of ``RECESS`` per to-quarter.
- The long-term tables: the ``MEDIAN`` of each block "ANNUAL AVERAGE OVER THE NEXT 5|10 YEARS:
  2025-2034" (and, from 2018, "FOLLOWING 5 YEARS: 2030-2034"), target the printed span.
- Third-quarter surveys: the headline "Natural Rate of Unemployment Estimated at 4.3 Percent"
  (``UBAR``, target ``long run``).

Besides the cells: the mean probability bins (labels and values per target year) and the unit
line printed under each Table One row ("(2017=100)").
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

NUMBER = re.compile(r"-?\d+(?:\.\d+)?|N\.A\.")
# A row: an optional "12." number, the printed name, then numbers only to the end of the line.
ROW = re.compile(r"^\s*(?:\d+\.\s+)?(\S.*?)((?:\s+(?:-?\d+(?:\.\d+)?|N\.A\.))+)\s*$")
TABLE = re.compile(r"\s*TABLE [A-Z]+\s*")

# Rows by printed name (whitespace collapsed, a trailing "*" dropped).
LEVEL_ROWS = {
    "GROSS DOMESTIC PRODUCT (GDP)": "NGDP", "GDP PRICE INDEX": "PGDP",
    "CORPORATE PROFITS AFTER TAXES": "CPROF", "UNEMPLOYMENT RATE": "UNEMP",
    "NONFARM PAYROLL EMPLOYMENT": "EMP", "INDUSTRIAL PRODUCTION": "INDPROD",
    "NEW PRIVATE HOUSING STARTS": "HOUSING", "3-MONTH TREASURY BILL RATE": "TBILL",
    "MOODY'S AAA CORP BOND YIELD": "BOND", "MOODY'S BAA CORP BOND YIELD": "BAABOND",
    "10-YEAR TREASURY BOND YIELD": "TBOND", "REAL GDP": "RGDP",
    "TOTAL CONSUMPTION EXPENDITURE": "RCONSUM", "NONRESIDENTIAL FIXED INVESTMENT": "RNRESIN",
    "RESIDENTIAL FIXED INVESTMENT": "RRESINV", "FEDERAL GOVERNMENT C & I": "RFEDGOV",
    "STATE AND LOCAL GOVT C & I": "RSLGOV", "CHANGE IN PRIVATE INVENTORIES": "RCBI",
    "NET EXPORTS": "REXPORT",
}
PRICE_ROWS = {"CONSUMER PRICE INDEX": "CPI", "CORE CONSUMER PRICE INDEX": "CORECPI",
              "PCE PRICE INDEX": "PCE", "CORE PCE PRICE INDEX": "COREPCE"}
SPREAD_ROWS = {"TBOND MINUS TBILL": "SPR_TBOND_TBILL", "AAA MINUS TBOND": "SPR_AAA_TBOND",
               "BAA MINUS TBOND": "SPR_BAA_TBOND", "BAA MINUS AAA": "SPR_BAA_AAA"}
# Table Two rows read, as (measure, variable): the percentage changes of the level variables.
NO_GROWTH = {"UNEMP", "TBILL", "BOND", "BAABOND", "TBOND", "RCBI", "REXPORT", "EMP"}
GROWTH_ROWS = {name: ("growth", code) for name, code in LEVEL_ROWS.items() if code not in NO_GROWTH}
GROWTH_ROWS |= {"(PERCENT CHANGE)": ("growth", "EMP"),
                "(AVG MONTHLY CHANGE)": ("avg_monthly_change", "EMP")}
DECLINE_ROWS = {"MEDIAN PROBABILITY": ("level", "RECESS"), "MEAN PROBABILITY": ("mean", "RECESS")}
# Long-term blocks: (block, printed column) -> variable. "FOLLOWING 5 YEARS" (from 2018) is the
# five-year forward rate the workbooks call CPI05YF05 and PCE05YF05.
LONG_TERM = {
    ("NEXT 5", "CPI INFLATION RATE"): "CPI5YR", ("NEXT 5", "PCE INFLATION RATE"): "PCE5YR",
    ("FOLLOWING 5", "CPI INFLATION RATE"): "CPI05YF05",
    ("FOLLOWING 5", "PCE INFLATION RATE"): "PCE05YF05",
    ("NEXT 10", "CPI INFLATION RATE"): "CPI10", ("NEXT 10", "PCE INFLATION RATE"): "PCE10",
    ("NEXT 10", "REAL GDP GROWTH RATE"): "RGDP10",
    ("NEXT 10", "PRODUCTIVITY GROWTH RATE"): "PROD10",
    ("NEXT 10", "STOCK RETURNS (S&P 500)"): "STOCK10",
    ("NEXT 10", "BOND RATE (10-YEAR)"): "BOND10",
    ("NEXT 10", "BILL RETURNS (3-MONTH)"): "BILL10",
}
LONG_TERM_COLUMNS = {column for _, column in LONG_TERM}
# Mean probability sections, by the words that open them, and their probability file.
BIN_SECTIONS = (("CIVILIAN UNEMPLOYMENT", "PRUNEMP"), ("CHANGES IN REAL GDP", "PRGDP"),
                ("CHANGES IN GDP PRICE INDEX", "PRPGDP"), ("CORE CPI INFLATION", "PRCCPI"),
                ("CORE PCE INFLATION", "PRCPCE"))


@dataclass
class Printed:
    """Everything one release prints that the Adapter checks or serves."""

    # (measure, variable, target) -> the number as printed, or "N.A."
    cells: dict[tuple[str, str, str], str] = field(default_factory=dict)
    # (probability file name, target year) -> ((bin label, printed percent), ...), top bin first
    bins: dict[tuple[str, int], tuple[tuple[str, str], ...]] = field(default_factory=dict)
    # variable -> the unit line under its Table One row, without parentheses ("2017=100")
    units: dict[str, str] = field(default_factory=dict)


def pdf_lines(body: bytes) -> list[str]:
    """The text of every page, laid out as printed (columns keep their positions)."""
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(body))
    lines: list[str] = []
    for page in reader.pages:
        lines.extend(page.extract_text(extraction_mode="layout").splitlines())
    return lines


class PdfDates(NamedTuple):
    """What a release PDF says of its saves, with, for an Archive copy, the origin's Last-Modified
    when the copy was taken."""

    created: datetime | None            # CreationDate
    modified: datetime | None           # ModDate
    origin: datetime | None = None      # x-archive-orig-last-modified

    @property
    def saved(self) -> datetime | None:
        """The latest save these dates show (a re-save can keep an older ModDate); None for an
        undated PDF, whatever the origin says."""
        if self.created is None and self.modified is None:
            return None
        return max(time for time in self if time is not None)


def pdf_dates(body: bytes) -> PdfDates:
    import pypdf

    info = pypdf.PdfReader(io.BytesIO(body)).metadata or {}
    created, modified = (pdf_date(str(info[key])) if key in info else None
                         for key in ("/CreationDate", "/ModDate"))
    return PdfDates(created, modified)


def pdf_date(text: str) -> datetime:
    """A PDF date ("D:20250213134145-05'00'") as UTC. A date without a zone could be local time
    anywhere, so it is read at its latest instant, UTC-12 (late, never early)."""
    match = re.fullmatch(r"D:(\d{14})(?:(Z)(?:00'?00'?)?|([+-])(\d{2})'?(\d{2})'?)?", text.strip())
    if match is None:
        raise ValueError(f"unreadable PDF date {text!r}")
    local = datetime.strptime(match[1], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    if match[2]:
        return local
    if not match[3]:
        return local + timedelta(hours=12)
    offset = timedelta(hours=int(match[4]), minutes=int(match[5]))
    return local - offset if match[3] == "+" else local + offset


def read_release(lines: list[str]) -> Printed:
    """What the release prints, from its layout text (``pdf_lines``)."""
    # pypdf splits some cells ("N.   A." in 2018Q3); a row must not fail on that.
    lines = [re.sub(r"N\.\s+A\.", "N.A.", line) for line in lines]
    printed = Printed()
    for kind, body in _tables(lines):
        if kind in ("levels", "prices", "spreads"):
            rows = {"levels": LEVEL_ROWS, "prices": PRICE_ROWS, "spreads": SPREAD_ROWS}[kind]
            _read_banner_table(body, rows, printed, units=kind == "levels")
        elif kind in ("growth", "decline"):
            _read_span_table(body, GROWTH_ROWS if kind == "growth" else DECLINE_ROWS, printed)
        elif kind == "bins":
            _read_bins(body, printed)
        elif kind == "long_term":
            _read_long_term(body, printed)
    for line in lines:
        # A headline of third-quarter surveys; pypdf splits its last word ("4.3P ercent").
        match = re.search(r"Natural Rate of Unemployment Estimated at\s*(\d+(?:\.\d+)?)", line)
        if match:
            printed.cells[("level", "UBAR", "long run")] = match[1]
    return printed


def _tables(lines: list[str]) -> Iterator[tuple[str, list[str]]]:
    """(kind, lines from the title to the next table) for every table whose title names a kind."""
    starts = [index for index, line in enumerate(lines) if TABLE.fullmatch(line)]
    for start, end in zip(starts, [*starts[1:], len(lines)]):
        title = " ".join(line.strip() for line in lines[start + 1:start + 4] if line.strip())
        kind = _table_kind(title)
        if kind is not None:
            yield kind, lines[start + 1:end]


def _table_kind(title: str) -> str | None:
    if title.startswith("MAJOR MACROECONOMIC INDICATORS"):
        return "growth" if "PERCENTAGE CHANGES" in title else "levels"
    if title.startswith("MAJOR PRICE INDICATORS"):
        return "prices"
    if title.startswith("YIELD SPREADS"):
        return "spreads"
    if "PROBABILITY OF DECLINE IN REAL GDP" in title:
        return "decline"
    if title.startswith("MEAN PROBABILIT"):
        return "bins"
    if "LONG-TERM" in title:
        return "long_term"
    return None


def _read_banner_table(body: list[str], rows: dict[str, str], printed: Printed, *,
                       units: bool) -> None:
    """A table headed by a banner (ACTUAL / FORECAST), an underline per column group, the years
    and the periods (Q1..Q4, ANNUAL). A header that does not read leaves the table unread."""
    columns = _banner_columns(body)
    if columns is None:
        return
    for index, (name, values) in _rows(body, len(columns)):
        code = rows.get(name)
        if code is None:
            continue
        for (target, actual), value in zip(columns, values, strict=True):
            printed.cells[("actual" if actual else "level", code, target)] = value
        unit = next((line.strip() for line in body[index + 1:index + 3] if line.strip()), "")
        if units and unit.startswith("(") and unit.endswith(")"):
            printed.units[code] = unit[1:-1]


def _banner_columns(body: list[str]) -> list[tuple[str, bool]] | None:
    """(target, under an ACTUAL banner) per column, or None when the header is not as expected."""
    header = next((i for i, line in enumerate(body[:15]) if "FORECASTERS" in line
                   and re.search(r"\bQ[1-4]\b|ANNUAL", line)), None)
    if header is None or header < 3:
        return None
    periods = re.findall(r"\bQ[1-4]\b|ANNUAL", body[header])
    years = list(re.finditer(r"\b\d{4}\b", body[header - 1]))
    segments = [(m.start(), m.end()) for m in re.finditer(r"_+", body[header - 2])]
    if len(years) != len(periods) or not segments:
        return None
    # Each banner word sits over the underline segment it overlaps most; a segment with no word
    # over it has no banner (2025Q4's jump-off quarter).
    banner: dict[int, str] = {}
    for word in re.finditer(r"\S+", body[header - 3]):
        overlap, segment = max((min(word.end(), end) - max(word.start(), start), i)
                               for i, (start, end) in enumerate(segments))
        if overlap <= 0:
            return None
        banner[segment] = word[0]
    columns = []
    for year, period in zip(years, periods, strict=True):
        middle = (year.start() + year.end()) / 2
        segment = next((i for i, (start, end) in enumerate(segments) if start <= middle < end),
                       None)
        if segment is None:
            return None
        target = year[0] if period == "ANNUAL" else f"{year[0]}:{period}"
        columns.append((target, banner.get(segment) == "ACTUAL"))
    return columns


def _read_span_table(body: list[str], rows: dict[str, tuple[str, str]], printed: Printed) -> None:
    """A table whose columns read "Q4 2024 / TO / Q1 2025" or "2024 / TO / 2025" over three
    lines (growth rates, the decline probability); each column's target is its to-period."""
    to_line = next((i for i, line in enumerate(body[:15])
                    if len(re.findall(r"\bTO\b", line)) >= 3), None)
    if to_line is None or to_line + 1 >= len(body):
        return
    span = re.compile(r"\bQ([1-4]) (\d{4})\b|\b(\d{4})\b")
    starts = span.findall(body[to_line - 1])
    targets = [f"{year}:Q{quarter}" if quarter else annual
               for quarter, year, annual in span.findall(body[to_line + 1])]
    if len(starts) != len(targets) or not targets:
        return
    for _, (name, values) in _rows(body, len(targets)):
        if name not in rows:
            continue
        measure, code = rows[name]
        for target, value in zip(targets, values, strict=True):
            printed.cells[(measure, code, target)] = value


def _rows(body: list[str], width: int) -> Iterator[tuple[int, tuple[str, list[str]]]]:
    """(line index, (printed name, values)) of each line that is a name and ``width`` numbers,
    or a name, the number of forecasters and ``width`` numbers."""
    for index, line in enumerate(body):
        match = ROW.match(line)
        if match is None:
            continue
        values = NUMBER.findall(match[2])
        if len(values) == width + 1 and values[0].isdigit():
            values = values[1:]                 # the NUMBER OF FORECASTERS column
        if len(values) == width:
            yield index, (re.sub(r"\s+", " ", match[1]).strip(" *"), values)


def _read_bins(body: list[str], printed: Printed) -> None:
    """Each "MEAN PROBABILITY ATTACHED TO ..." section: the column header over an underline
    ("2025", "2024-2025", "24Q4 TO 25Q4"), then one row per bin, label first."""
    opens = [i for i, line in enumerate(body) if "MEAN PROBABILITY ATTACHED TO" in line]
    for start, end in zip(opens, [*opens[1:], len(body)]):
        heading = " ".join(line.strip() for line in body[start:start + 3])
        name = next((code for words, code in BIN_SECTIONS if words in heading), None)
        underline = next((i for i in range(start, end)
                          if re.fullmatch(r"[\s_]*_{5,}[\s_]*", body[i])), None)
        if name is None or underline is None:
            continue
        header = re.split(r"\s{2,}", body[underline - 1].strip())
        years = [_column_year(column) for column in header]
        if None in years:
            continue                            # an unexpected header: the bins stay unread
        rows: list[tuple[str, list[str]]] = []
        for line in body[underline + 1:end]:
            tokens = re.split(r"\s{2,}", line.strip())
            values = tokens[-len(years):]
            if len(tokens) > len(years) and all(NUMBER.fullmatch(value) for value in values):
                rows.append((re.sub(r"\s+", " ", " ".join(tokens[:-len(years)])), values))
        for position, year in enumerate(years):
            printed.bins[(name, year)] = tuple((label, values[position]) for label, values in rows)


def _column_year(column: str) -> int | None:
    """The target year a bin column names: "2025", "2024-2025" or "24Q4 TO 25Q4"."""
    if match := re.fullmatch(r"(?:\d{4}-)?(\d{4})", column):
        return int(match[1])
    if match := re.fullmatch(r"\d{2}Q4 TO (\d{2})Q4", column):
        return 2000 + int(match[1])
    return None


def _read_long_term(body: list[str], printed: Printed) -> None:
    """The MEDIAN of each column of each "ANNUAL AVERAGE OVER THE ... YEARS: 2025-2034" block.
    The additional 10-year forecasts (first-quarter surveys) are their own table from 2018 and
    blocks of the same table in 2017; both read alike."""
    block = span = None
    columns: list[str] = []
    for line in body:
        heading = re.search(
            r"ANNUAL AVERAGE OVER THE (NEXT|FOLLOWING) (5|10) YEARS:\s*(\d{4})-(\d{4})", line)
        if heading:
            block, span, columns = f"{heading[1]} {heading[2]}", f"{heading[3]}-{heading[4]}", []
            continue
        names = re.split(r"\s{2,}", line.strip())
        if names and all(name in LONG_TERM_COLUMNS for name in names):
            columns = names
            continue
        medians = re.findall(r"\bMEDIAN\s+(-?\d+\.\d+|N\.A\.)", line)
        if medians and block is not None and len(medians) == len(columns):
            for column, value in zip(columns, medians, strict=True):
                code = LONG_TERM.get((block, column))
                if code is not None:
                    printed.cells[("level", code, span)] = value
