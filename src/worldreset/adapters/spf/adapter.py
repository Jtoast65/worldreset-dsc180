"""Philadelphia Fed Survey of Professional Forecasters: one layer of medians (see README.md).

One Record per survey x variable x target period. Values come from the Philadelphia Fed's
workbooks (``medianLevel.xlsx``, ``medianGrowth.xlsx``, the decline-probability files and the
``Mean_PR<VAR>_Level.xlsx`` probability files); each survey's release PDF is the proof. Every
value the release prints is checked: the workbook value, rounded to the printed decimals, must
equal the printed number. A mismatch fails closed (a Gap, no Record) unless an erratum in
``ERRATA`` names that cell: then the printed numbers are the first print, visible at the
survey's release, and the workbook values a later version at the end of the erratum's day (New
York). A printed row the reader cannot find is a Gap too, never "not printed". A selection:

    {"first_survey": "2025Q1", "last_survey": "2025Q1", "probabilities": ["PRGDP"],
     "pdfs": {"2025Q1": "pdf/spfq125.pdf"}}

``pdfs`` names each survey's first-print PDF among the Raw captures (``acquire.py`` writes it: the
first whole Wayback copy for 2017Q1-2022Q2, whose live files were re-saved in May 2022, and the
live file after). The other Raw captures under raw_root: ``spf-release-dates.txt``, the two median
workbooks, ``Median_RECESS_Level.xlsx``, ``Mean_RECESS_Level.xlsx`` and ``Mean_<name>_Level.xlsx``
for each name in ``probabilities``.

The workbooks' ``<VAR>1`` column is the panel's median view of the quarter before the survey,
not the actual the PDF prints: the printed actual is a Record of kind ``actual_as_printed`` with
the PDF's value, and column 1 is served only where the release prints that quarter as a forecast
(2025Q4, after the shutdown). ``#N/A`` is a Record of kind ``missing``, never filled.
"""

from __future__ import annotations

import base64
import hashlib
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.sas_workbook import read_sheet, sheet_names
from worldreset.adapters.spf.release_pdf import (
    PdfDates,
    Printed,
    pdf_dates,
    pdf_lines,
    read_release,
)
from worldreset.adapters.wayback import CdxRow, origin_last_modified, read_copy, read_listing
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "spf"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "spf-v7"      # raise it whenever a parsing or time rule changes
ZONE = "America/New_York"
LICENSE_TAG = "frb-philadelphia:public-data-with-attribution:attribution"
RELEASE_DATES = "spf-release-dates.txt"
LEVEL_BOOK, GROWTH_BOOK = "medianLevel.xlsx", "medianGrowth.xlsx"
RECESS_MEDIAN, RECESS_MEAN = "Median_RECESS_Level.xlsx", "Mean_RECESS_Level.xlsx"
ERRATA_FILE = "spf-errata.pdf"
PRINTED = "printed"
ERRATA_URL = ("https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/"
              "survey-of-professional-forecasters/spf-errata.pdf")


@dataclass(frozen=True, order=True)
class Survey:
    year: int
    quarter: int

    @classmethod
    def parse(cls, text: str) -> Survey:
        match = re.fullmatch(r"(\d{4}):?Q([1-4])", text.strip().upper())
        if not match:
            raise ValueError(f"not a survey quarter: {text!r}")
        return cls(int(match[1]), int(match[2]))

    @property
    def label(self) -> str:
        return f"{self.year}:Q{self.quarter}"

    @property
    def code(self) -> str:
        return f"{self.year}Q{self.quarter}"

    def quarter_at(self, offset: int) -> str:
        n = self.year * 4 + self.quarter - 1 + offset
        return f"{n // 4}:Q{n % 4 + 1}"


@dataclass(frozen=True)
class Erratum:
    """A correction posted in ``spf-errata.pdf``: the survey, the day, and the (variable, target)
    Records whose workbook values it changed (the level, the probability bins or both)."""

    survey: Survey
    posted: date
    cells: frozenset[tuple[str, str]]


# Errata posted inside the window. 2025-05-16: one forecaster's 2025Q1 answers for 2028 were
# removed, which moved the real GDP median for 2028 (printed 25291, now 25297.09) and the real
# GDP probability bins for 2028 (the bins of 2025 to 2027 are unchanged against the print).
ERRATA = (Erratum(Survey(2025, 1), date(2025, 5, 16), frozenset({("RGDP", "2028")})),)
# The SHA-256 of the spf-errata.pdf ERRATA was written from (its heading reads "Last Updated: May
# 16, 2025"; the heading is typed by hand, so the bytes are what is pinned). A run whose capture of
# the file differs stops: someone reads it, adds the corrections that touch the window to ERRATA,
# and pins the new file.
ERRATA_FILE_SHA256 = "66af58676a72364ee40dbddeac657231ef81f715dbfba16502c7a013ba2ecab7"

FIRST_CHECKED = Survey(2017, 1)     # the first release the reader was checked on (the window's)

# Columns the release prints without an ACTUAL banner although some rows in them are actuals.
# 2025Q4: the shutdown left 2025:Q3 without data, and the release says (page 7, "No Historical
# Data for 2025 Q3"): "The forecasters provided a projection for this data point. The only
# exceptions are for the interest rates and the CPI inflation rates. The survey reports the
# actual historical values for these variables." Its yield-spread table heads that column
# ACTUAL, and spf-release-dates.txt has the same footnote.
UNBANNERED_ACTUALS = {Survey(2025, 4): frozenset({"TBILL", "TBOND", "BOND", "BAABOND", "CPI",
                                                  "CORECPI"})}
# Printed actuals the release says it computed from Haver's interpolated October 2025 values (the
# shutdown cancelled October's unemployment and CPI data); served with flag interpolated_jump_off.
# 2026Q1: "We computed 2025 Q4 and the full year of 2025"; 2026Q2: "2026 Q1 (for CPI inflation and
# core CPI inflation) and the full year of 2025 (for unemployment rate, CPI inflation, and core CPI
# inflation)"; 2026Q3: "the full year 2025 (for unemployment rate, CPI inflation, and core CPI
# inflation)".
_OCTOBER_2025 = ("UNEMP", "CPI", "CORECPI")
INTERPOLATED_ACTUALS = {
    Survey(2026, 1): frozenset((code, target) for code in _OCTOBER_2025 for target in ("2025:Q4", "2025")),
    Survey(2026, 2): frozenset({("CPI", "2026:Q1"), ("CORECPI", "2026:Q1")}
                               | {(code, "2025") for code in _OCTOBER_2025}),
    Survey(2026, 3): frozenset((code, "2025") for code in _OCTOBER_2025),
}


@dataclass(frozen=True)
class Variable:
    """A workbook sheet as a served variable.

    ``printed_from`` is the first survey whose release prints the median (None: never printed,
    served with flag ``not_in_printed_tables``). ``growth``: Table Two prints its percent change,
    which is served. ``published_from`` is the first survey at whose release the series was
    public at all; earlier surveys skip the variable.
    """

    label: str
    unit: str
    printed_from: Survey | None = FIRST_CHECKED
    growth: bool = False
    published_from: Survey | None = None


def _level(label: str, unit: str, growth: bool = False) -> Variable:
    return Variable(label, unit, growth=growth)


def _implied(label: str, unit: str = "percent, annual rate",
             published_from: Survey | None = None) -> Variable:
    return Variable(f"{label} (implied)", unit, printed_from=None, published_from=published_from)


# Units of index and chained-dollar variables carry the base year the release prints (see unit()).
VARIABLES: dict[str, Variable] = {
    "NGDP": _level("Nominal GDP", "$ billions, SAAR", growth=True),
    "PGDP": _level("GDP price index", "index", growth=True),
    "CPROF": _level("Corporate profits after tax", "$ billions, SAAR", growth=True),
    "UNEMP": _level("Unemployment rate", "percent"),
    "EMP": _level("Nonfarm payroll employment", "thousands", growth=True),
    "INDPROD": _level("Industrial production index", "index", growth=True),
    "HOUSING": _level("Housing starts", "millions, annual rate", growth=True),
    "TBILL": _level("3-month Treasury bill rate", "percent"),
    "BOND": _level("Moody's Aaa corporate bond yield", "percent"),
    "BAABOND": _level("Moody's Baa corporate bond yield", "percent"),
    "TBOND": _level("10-year Treasury bond yield", "percent"),
    "RGDP": _level("Real GDP", "chained", growth=True),
    "RCONSUM": _level("Real personal consumption expenditures", "chained", growth=True),
    "RNRESIN": _level("Real nonresidential fixed investment", "chained", growth=True),
    "RRESINV": _level("Real residential fixed investment", "chained", growth=True),
    "RFEDGOV": _level("Real federal government consumption and investment", "chained", growth=True),
    "RSLGOV": _level("Real state and local government consumption and investment", "chained",
                     growth=True),
    "RCBI": _level("Real change in private inventories", "chained"),
    "REXPORT": _level("Real net exports", "chained"),
    "CPI": _level("CPI inflation rate", "percent, annual rate"),
    "CORECPI": _level("Core CPI inflation rate", "percent, annual rate"),
    "PCE": _level("PCE inflation rate", "percent, annual rate"),
    "COREPCE": _level("Core PCE inflation rate", "percent, annual rate"),
    # Printed in the "YIELD SPREADS" table from 2018Q1; the 2017 releases print none.
    "SPR_TBOND_TBILL": Variable("10-year Treasury bond yield minus 3-month Treasury bill rate",
                                "percentage points", printed_from=Survey(2018, 1)),
    "SPR_BAA_AAA": Variable("Moody's Baa minus Aaa corporate bond yield", "percentage points",
                            printed_from=Survey(2018, 1)),
    "SPR_BAA_TBOND": Variable("Moody's Baa corporate bond yield minus 10-year Treasury bond yield",
                              "percentage points", printed_from=Survey(2018, 1)),
    "SPR_AAA_TBOND": Variable("Moody's Aaa corporate bond yield minus 10-year Treasury bond yield",
                              "percentage points", printed_from=Survey(2018, 1)),
    "RECESS": _level("Probability of a decline in real GDP from the quarter before", "percent"),
    "CPI5YR": _level("CPI inflation, annual average over the next 5 years", "percent"),
    "PCE5YR": _level("PCE inflation, annual average over the next 5 years", "percent"),
    "CPI10": _level("CPI inflation, annual average over the next 10 years", "percent"),
    "PCE10": _level("PCE inflation, annual average over the next 10 years", "percent"),
    # First-quarter surveys only.
    "RGDP10": _level("Real GDP growth, annual average over the next 10 years", "percent"),
    "PROD10": _level("Productivity growth, annual average over the next 10 years", "percent"),
    "STOCK10": _level("S&P 500 return, annual average over the next 10 years", "percent"),
    "BOND10": _level("10-year Treasury bond yield, average over the next 10 years", "percent"),
    "BILL10": _level("3-month Treasury bill return, annual average over the next 10 years",
                     "percent"),
    # Third-quarter surveys only, printed in the text ("Natural Rate of Unemployment Estimated at").
    "UBAR": _level("Natural rate of unemployment", "percent"),
    # Printed from 2018Q1 as "ANNUAL AVERAGE OVER THE FOLLOWING 5 YEARS" (named CPIF5 and PCEF5
    # in the workbooks until July 2026); the 2017 releases print no such block.
    "CPI05YF05": Variable("CPI inflation, 5-year forward 5-year annual average", "percent",
                          printed_from=Survey(2018, 1)),
    "PCE05YF05": Variable("PCE inflation, 5-year forward 5-year annual average", "percent",
                          printed_from=Survey(2018, 1)),
    # Implied forecasts the workbooks compute from the medians; never printed.
    # Added to the workbooks in July 2026 with their whole history (documentation section 11):
    # before the 2026Q3 release none of them was public, so earlier surveys never serve them.
    "CPI02YF03": _implied("CPI inflation, 3-year forward 2-year annual average",
                          published_from=Survey(2026, 3)),
    "PCE02YF03": _implied("PCE inflation, 3-year forward 2-year annual average",
                          published_from=Survey(2026, 3)),
    "CPI07YF03": _implied("CPI inflation, 3-year forward 7-year annual average",
                          published_from=Survey(2026, 3)),
    "PCE07YF03": _implied("PCE inflation, 3-year forward 7-year annual average",
                          published_from=Survey(2026, 3)),
}
_INFLATION = {"PGDP": "GDP price", "CPI": "CPI", "CCPI": "core CPI", "PCE": "PCE",
              "CPCE": "core PCE"}
_HORIZON = {"1": "same-quarter", "2": "next-quarter", "3": "average of same- and next-quarter"}
VARIABLES |= {f"RR{n}_TBILL_{index}": _implied(
    f"Real 3-month Treasury bill rate: the bill rate minus {_HORIZON[n]} {name} inflation",
    "percentage points") for index, name in _INFLATION.items() for n in _HORIZON}

# The variables each implied series is computed from (documentation, "Implied Forecasts"). Where an
# implied series is not checked against the print, a correction is seen only on its parents: a
# parent that fails its check takes the series down with it.
DERIVED_FROM: dict[str, frozenset[str]] = {
    "SPR_TBOND_TBILL": frozenset({"TBOND", "TBILL"}), "SPR_BAA_AAA": frozenset({"BAABOND", "BOND"}),
    "SPR_BAA_TBOND": frozenset({"BAABOND", "TBOND"}), "SPR_AAA_TBOND": frozenset({"BOND", "TBOND"}),
    "CPI05YF05": frozenset({"CPI5YR", "CPI10"}), "PCE05YF05": frozenset({"PCE5YR", "PCE10"}),
    "CPI02YF03": frozenset({"CPI", "CPI5YR"}), "PCE02YF03": frozenset({"PCE", "PCE5YR"}),
    "CPI07YF03": frozenset({"CPI", "CPI10"}), "PCE07YF03": frozenset({"PCE", "PCE10"}),
} | {f"RR{n}_TBILL_{index}": frozenset({"TBILL", parent}) for n in "123"
     for index, parent in (("PGDP", "PGDP"), ("CPI", "CPI"), ("CCPI", "CORECPI"), ("PCE", "PCE"),
                           ("CPCE", "COREPCE"))}

# The year span each single-value sheet averages over, from the survey year y (documentation,
# Tables 2 and 2A); the release prints the same spans ("NEXT 10 YEARS: 2025-2034").
SPANS: dict[str, tuple[int, int]] = {
    "CPI5YR": (0, 4), "PCE5YR": (0, 4), "CPI10": (0, 9), "PCE10": (0, 9), "RGDP10": (0, 9),
    "PROD10": (0, 9), "STOCK10": (0, 9), "BOND10": (0, 9), "BILL10": (0, 9),
    "CPI05YF05": (5, 9), "PCE05YF05": (5, 9), "CPI02YF03": (3, 4), "PCE02YF03": (3, 4),
    "CPI07YF03": (3, 9), "PCE07YF03": (3, 9),
}
# medianGrowth.xlsx sheets: (variable, measure). Payrolls have two: percent change and the
# average monthly change in thousands.
GROWTH_SHEETS = {code: (code, "growth") for code, variable in VARIABLES.items()
                 if variable.growth and code != "EMP"}
GROWTH_SHEETS |= {"EMP_PCG": ("EMP", "growth"), "EMP_AVG": ("EMP", "avg_monthly_change")}
# Probability files and the variable whose annual rows carry their mean bins.
PROBABILITIES = {"PRGDP": "RGDP", "PRUNEMP": "UNEMP", "PRPGDP": "PGDP", "PRCCPI": "CORECPI",
                 "PRCPCE": "COREPCE"}
PROBABILITY_OF = {code: name for name, code in PROBABILITIES.items()}


def probability_file(name: str) -> str:
    return f"Mean_{name}_Level.xlsx"


# Target years per probability file: one block of bins per year from the survey year on.
BIN_YEARS = {"PRGDP": 4, "PRUNEMP": 4, "PRPGDP": 2, "PRCCPI": 2, "PRCPCE": 2}

Book = dict[str, dict[Survey, dict[str, float | None]]]      # sheet -> survey -> column -> value


def selected_surveys(selection: Mapping[str, Any]) -> list[Survey]:
    first, last = Survey.parse(selection["first_survey"]), Survey.parse(selection["last_survey"])
    if last < first:
        raise ValueError("last_survey is before first_survey")
    if first < FIRST_CHECKED:
        # Earlier releases print other layouts nobody has checked the reader on: served, they
        # would go out unchecked, the erratum gate off.
        raise ValueError(f"the release reader is checked from {FIRST_CHECKED.code} on")
    return [Survey(n // 4, n % 4 + 1)
            for n in range(first.year * 4 + first.quarter - 1, last.year * 4 + last.quarter)]


def release_dates(text: str) -> dict[Survey, date]:
    """News Release Date per survey from ``spf-release-dates.txt``: the year is printed once a
    block, so a year or quarter line that does not read would move the lines after it to another
    year; it raises instead, as does a survey listed twice."""
    dates: dict[Survey, date] = {}
    year = None
    for line in text.splitlines():
        if not re.match(r"^\s*(?:\d{4}\b|Q[1-4]\b)", line):
            continue                            # titles, headings, footnotes
        match = re.fullmatch(r"\s*(?:(\d{4})\s+)?Q([1-4])\s+\S+\s+(\d{1,2})/(\d{1,2})/(\d{2})\**\s*",
                             line)
        year = int(match[1]) if match and match[1] else year
        if match is None or year is None:
            raise ValueError(f"{RELEASE_DATES}: unreadable line {line!r}")
        survey, yy = Survey(year, int(match[2])), int(match[5])
        if survey in dates:
            raise ValueError(f"{RELEASE_DATES}: {survey.code} listed twice")
        dates[survey] = date(2000 + yy if yy < 60 else 1900 + yy, int(match[3]), int(match[4]))
    return dates


def file_rows(rows: list[CdxRow], survey: Survey) -> list[CdxRow]:
    """The rows of a year folder's listing that are captures of the survey's release PDF (a
    prefix listing names each row's own spelling: with ``?la=en``, without ``www``)."""
    name = f"/{survey.year}/spfq{survey.quarter}{survey.year % 100:02d}.pdf"
    return [row for row in rows if urlsplit(row.original).path.lower().endswith(name)]


def proven_print(dates: PdfDates, release_end: datetime, digest: str, rows: list[CdxRow]) -> bool:
    """A release PDF proves what was printed when it says it was last saved by the end of the
    release day. An undated PDF proves nothing, nor does one created by then and modified after:
    by its own dates a later save of an earlier file (the May 2022 re-saves). Any other later
    save stands only when the Archive's listing holds this very file (a capture with its
    ``digest``) and no capture of other content before this file's first capture (nor before its
    save). ``rows``: the PDF's rows of listings that cover the release day through the save."""
    saved = dates.saved
    if saved is None:
        return False
    if saved <= release_end:
        return True
    if dates.created is not None and dates.created <= release_end:
        return False
    # A revisit ("-") is the Archive finding the same bytes again: content seen at that time.
    captures = [row for row in rows if row.statuscode in ("200", "-")]
    own = [row.time for row in captures if row.digest == digest]
    if not own:
        return False
    bound = max(saved, min(own))
    return not any(row.digest != digest and row.time < bound for row in captures)


def listing_span(requested_url: str, survey: Survey) -> tuple[datetime, datetime]:
    """The first and last instant a listing of the survey's year folder covers, read from the
    request that fetched it (``from`` and ``to`` are whole UTC days). Any other listing raises."""
    query = {name: values[0] for name, values in parse_qs(urlsplit(requested_url).query).items()}
    if query.get("matchType") != "prefix" or not query.get("url", "").endswith(f"/{survey.year}/spfq"):
        raise ValueError(f"not a listing of the {survey.year} release PDFs: {requested_url}")
    first = datetime.strptime(query["from"], "%Y%m%d").replace(tzinfo=UTC)
    last = datetime.strptime(query["to"], "%Y%m%d").replace(tzinfo=UTC) + timedelta(days=1)
    return first, last - timedelta(microseconds=1)


def pdf_digest(body: bytes) -> str:
    """The Archive's digest of a body: base32 SHA-1 of the bytes as stored."""
    return base64.b32encode(hashlib.sha1(body).digest()).decode()


# ---------------------------------------------------------------- the workbooks

def read_book(path: Path, *, growth: bool = False) -> Book:
    """{sheet: {survey: {column: value}}} from a median workbook (or a decline-probability file).

    A column is the horizon suffix of its header: ``1``..``6`` (quarters -1..+4 from the survey
    quarter), ``A``..``D`` (the survey year +0..+3), or ``""`` for a sheet with one value
    (``CPI10``). Growth headers read ``dngdp2`` (``dempa2``, ``dempb2`` for payrolls).
    """
    book: Book = {}
    for name in sheet_names(path):
        rows = read_sheet(path, name)
        header = [str(cell) for cell in rows[0]]
        if [cell.upper() for cell in header[:2]] != ["YEAR", "QUARTER"]:
            raise ValueError(f"unrecognised header in {path.name}:{name}: {header[:3]}")
        sheet = name.strip().upper()
        columns = [_column(path, sheet, head, growth) for head in header[2:]]
        table = book.setdefault(sheet, {})
        for row in rows[1:]:
            if not row or row[0] is None:
                continue
            table[Survey(int(row[0]), int(row[1]))] = dict(zip(columns, _cells(row, columns), strict=True))
    return book


def _cells(row: list[str | float | None], columns: list[str]) -> list[float | None]:
    """A data row's values after YEAR and QUARTER, one per column. The sheet reader stops at a
    row's last cell, so a row ending in empty cells is shorter than the header."""
    cells = row[2:]
    if len(cells) > len(columns):
        raise ValueError(f"a row with {len(cells)} values under {len(columns)} columns: {row[:2]}")
    return [number(cell) for cell in cells] + [None] * (len(columns) - len(cells))


def _column(path: Path, sheet: str, header: str, growth: bool) -> str:
    text = header.strip().upper()
    match = (re.fullmatch(r"D[A-Z_]+([2-6])", text) if growth
             else re.fullmatch(re.escape(sheet) + r"(?:_?([1-6A-D]))?", text))
    if match is None:
        raise ValueError(f"unrecognised column {header!r} in {path.name}:{sheet}")
    return match[1] or ""


def read_columns(path: Path, name: str) -> dict[Survey, list[float | None]]:
    """{survey: [cells in column order]} from a one-sheet file whose columns are ``<name>1`` to
    ``<name>N``: the mean probability bins (``Mean_PRGDP_Level.xlsx``: one block of bins per
    target year from the survey year on, the top bin first) or the decline probabilities
    (``Median_RECESS_Level.xlsx``: the survey quarter and the next four)."""
    rows = read_sheet(path)
    header = [str(cell).upper() for cell in rows[0]]
    if header[:2] != ["YEAR", "QUARTER"] or header[2:] != [f"{name}{n}"
                                                           for n in range(1, len(header) - 1)]:
        raise ValueError(f"unrecognised header in {path.name}: {header[:4]}..{header[-1:]}")
    return {Survey(int(row[0]), int(row[1])): _cells(row, header[2:])
            for row in rows[1:] if row and row[0] is not None}


def number(cell: str | float | None) -> float | None:
    """A workbook cell as a number; ``#N/A`` or empty is None (missing, never filled)."""
    if cell is None or cell == "#N/A":
        return None
    if isinstance(cell, float):
        return None if math.isnan(cell) else cell
    raise ValueError(f"unexpected workbook cell {cell!r}")


def as_number(printed: str | None) -> float | None:
    return None if printed in (None, "N.A.") else float(printed)


def matches_print(value: float | None, printed: str) -> bool:
    """The workbook value rounded to the printed decimals equals the printed number."""
    if printed == "N.A.":
        return value is None
    if value is None:
        return False
    decimals = len(printed.split(".")[1]) if "." in printed else 0
    return abs(value - float(printed)) <= 0.5 * 10 ** -decimals + 1e-9


def target_of(survey: Survey, code: str, column: str) -> tuple[str, str]:
    """(target period, horizon) of a workbook column."""
    if code == "RECESS":                        # RECESS1..5: the survey quarter and the next four
        return survey.quarter_at(int(column) - 1), "quarterly"
    if column.isdigit():
        return survey.quarter_at(int(column) - 2), "quarterly"
    if column:
        return str(survey.year + "ABCD".index(column)), "annual"
    if code == "UBAR":
        return "long run", "long-term"
    first, last = SPANS[code]
    return f"{survey.year + first}-{survey.year + last}", "long-term"


def unit(code: str, printed: Printed) -> str | None:
    """The unit, with the base year the release prints under the row ("(2017=100)"). Chained
    dollars share the GDP price index's base year (BEA moves both at once; the SPF documentation
    dates each move: 2018Q3, 2023Q4). None when the release's base-year line was not read."""
    base = VARIABLES[code].unit
    if base == "index":
        line = printed.units.get(code, "")
        return f"index, {line}" if re.fullmatch(r"\d{4}=100", line) else None
    if base == "chained":
        line = printed.units.get("PGDP", "")
        if re.fullmatch(r"\d{4}=100", line):
            return f"billions of chained {line[:4]} dollars, SAAR"
        return None
    return base


# ---------------------------------------------------------------- the Adapter

@dataclass(frozen=True)
class Sources:
    """The workbooks of one run, read once, with the captures their values cite."""

    levels: Book                                # medianLevel.xlsx, and RECESS from its own file
    growth: Book
    recess_mean: dict[Survey, list[float | None]]           # RECESS1..5
    probabilities: dict[str, dict[Survey, list[float | None]]]
    captures: dict[str, CapturedArtifact]       # by Raw capture filename


@dataclass
class Cell:
    """One Record's values: a workbook column and what the other files hold for its target."""

    column: str
    target: str
    horizon: str
    value: float | None
    growth: float | None = None
    avg_monthly_change: float | None = None
    mean: float | None = None
    probabilities: list[list[Any]] | None = None


class SpfAdapter:
    """Read the workbooks, check them against each survey's release PDF, emit one Record per
    survey x variable x target period (and a later version where an erratum changed a cell)."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.surveys = selected_surveys(self.selection)
        unknown = set(self.selection.get("probabilities", [])) - set(PROBABILITIES)
        if unknown:
            raise ValueError(f"unknown probability files: {sorted(unknown)}")
        for erratum in ERRATA:
            for code, _ in erratum.cells:
                printed_from = VARIABLES[code].printed_from
                if printed_from is None or erratum.survey < printed_from:
                    # Its first print cannot be read back, so no version could open at the release.
                    raise ValueError(f"an erratum names {code}, which {erratum.survey.code}'s "
                                     "release does not print")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.surveys[-1].code)
        captures: dict[str, CapturedArtifact] = {}
        needed = (RELEASE_DATES, ERRATA_FILE, LEVEL_BOOK, GROWTH_BOOK, RECESS_MEDIAN, RECESS_MEAN)
        bins = self.selection.get("probabilities", [])
        for name in (*needed, *map(probability_file, bins)):
            try:
                captures[name] = recorder.load(name)
            except FileNotFoundError:
                recorder.gap(name, "capture_unavailable")      # no period: holds the frontier
        if any(name not in captures for name in needed):
            return recorder.finish()
        if captures[ERRATA_FILE].sha256 != ERRATA_FILE_SHA256:
            raise ValueError(f"{ERRATA_FILE} is not the file ERRATA was written from (sha256 "
                             f"{captures[ERRATA_FILE].sha256}): add its corrections that touch the "
                             "window to ERRATA, then pin ERRATA_FILE_SHA256")
        released = release_dates(captures[RELEASE_DATES].path.read_bytes().decode("latin-1"))
        levels = read_book(captures[LEVEL_BOOK].path)
        if "RECESS" in levels:
            raise ValueError(f"{LEVEL_BOOK} now has a RECESS sheet: which file is the median?")
        median = read_columns(captures[RECESS_MEDIAN].path, "RECESS")
        levels["RECESS"] = {survey: {str(n): value for n, value in enumerate(values, start=1)}
                            for survey, values in median.items()}
        sources = Sources(
            levels, read_book(captures[GROWTH_BOOK].path, growth=True),
            read_columns(captures[RECESS_MEAN].path, "RECESS"),
            {name: read_columns(captures[probability_file(name)].path, name)
             for name in bins if probability_file(name) in captures},
            captures)
        for sheet in sorted(set(sources.levels) - set(VARIABLES)):
            # A new sheet is a new variable whose history may have become public only now (four
            # did in July 2026): it is never served until someone dates it.
            recorder.gap(f"{LEVEL_BOOK}#{sheet}", "unknown_variable")
        for sheet in sorted(set(sources.growth) - set(GROWTH_SHEETS)):
            recorder.gap(f"{GROWTH_BOOK}#{sheet}", "unknown_variable")
        dated = [survey for survey in self.surveys if survey in released]
        if dated:
            recorder.window({survey.code: end_of_day(released[survey], ZONE) for survey in dated})
        for survey in self.surveys:
            if survey not in released:
                # The list was captured before this survey's line was added. The Gap names no
                # period, so it holds the frontier before every survey; no day is guessed.
                recorder.gap(RELEASE_DATES, f"release_date_unknown:{survey.code}")
                continue
            pdf_name = self.selection["pdfs"].get(survey.code)
            if pdf_name is None:                # acquire.py found no whole first print
                recorder.gap(None, "pdf_not_captured", period=survey.code)
                continue
            try:
                pdf = recorder.load(pdf_name)
                body = (read_copy(recorder.load, pdf_name) if pdf_name.startswith("wayback/")
                        else pdf.path.read_bytes())
            except FileNotFoundError:
                recorder.gap(pdf_name, "pdf_unavailable", period=survey.code)
                continue
            if not self._proves(recorder, survey, pdf, body, released[survey]):
                # Undated, or saved after its release day without a covering listing that shows
                # it was the print: the first print may be another file.
                recorder.gap(pdf_name, "first_print_unproven", period=survey.code)
                continue
            _Survey(recorder, survey, released[survey], read_release(pdf_lines(body)), pdf,
                    captures[RELEASE_DATES], sources).emit()
        return recorder.finish()

    def _proves(self, recorder: RunRecorder, survey: Survey, pdf: CapturedArtifact, body: bytes,
                released: date) -> bool:
        """The PDF the selection names proves the release (``proven_print``): its save time is
        the later of its own dates and, for an Archive copy, the origin's Last-Modified. Evidence
        the selection names but the store lacks, or a listing that does not cover the release day
        through the save, proves nothing."""
        dates = pdf_dates(body)
        if pdf.locator.startswith("wayback/"):
            dates = dates._replace(origin=origin_last_modified(recorder.load, pdf.locator))
        saved, release_end = dates.saved, end_of_day(released, ZONE)
        if saved is None or saved <= release_end:
            return saved is not None
        try:
            listings = [recorder.load(name)
                        for name in self.selection.get("listings", {}).get(str(survey.year), [])]
        except FileNotFoundError:
            return False
        spans = [listing_span(listing.requested_url, survey) for listing in listings]
        if not spans or any(first.date() > released or last < saved for first, last in spans):
            return False
        rows = [row for listing in listings for row in read_listing(listing.path)]
        return proven_print(dates, release_end, pdf_digest(pdf.path.read_bytes()),
                            file_rows(rows, survey))


class _Survey:
    """The Records and Gaps of one survey."""

    def __init__(self, recorder: RunRecorder, survey: Survey, released: date, printed: Printed,
                 pdf: CapturedArtifact, dates: CapturedArtifact, sources: Sources) -> None:
        self.recorder, self.survey, self.printed, self.pdf = recorder, survey, printed, pdf
        self.dates, self.sources = dates, sources
        self.opened = end_of_day(released, ZONE)
        self.errata = {cell: erratum for erratum in ERRATA if erratum.survey == survey
                       for cell in erratum.cells}
        jump_off = survey.quarter_at(-1)
        for code in UNBANNERED_ACTUALS.get(survey, ()):
            printed.cells[("actual", code, jump_off)] = printed.cells.pop(("level", code, jump_off))

    def emit(self) -> None:
        # Variables the print did not confirm, and every one an erratum names in this survey:
        # a corrected answer can move an implied series while the parent's median stays put.
        failed: set[str] = {code for code, _ in self.errata}
        implied: list[str] = []                 # unchecked implied series, decided after parents
        for code, variable in VARIABLES.items():
            if variable.published_from is not None and self.survey < variable.published_from:
                continue
            checked = variable.printed_from is not None and variable.printed_from <= self.survey
            if not checked and code in DERIVED_FROM:
                implied.append(code)
            elif not self._variable(code, checked):
                failed.add(code)
        for code in implied:
            if DERIVED_FROM[code] & failed and self._row(code):
                # Built from the same answers as a parent the print contradicts, did not show, or
                # an erratum corrected: its value today may carry the correction, and nothing
                # printed checks it.
                self.recorder.gap(f"{LEVEL_BOOK}#{code}", "parent_unconfirmed",
                                  period=self.survey.code)
                continue
            self._variable(code, checked=False)

    def _row(self, code: str) -> dict[str, float | None]:
        """The variable's workbook row for the survey; empty when it holds no value."""
        row = self.sources.levels.get(code, {}).get(self.survey, {})
        return row if any(value is not None for value in row.values()) else {}

    def _variable(self, code: str, checked: bool) -> bool:
        """Emit one variable's Records, or its Gap; False when the print did not confirm it."""
        row = self._row(code)
        if not row or self._side_row_missing(code):
            prints = any(measure == "level" and owner == code and text != "N.A."
                         for (measure, owner, _), text in self.printed.cells.items())
            if checked and prints:
                # The release prints values the workbooks do not hold for this survey.
                self.recorder.gap(f"{LEVEL_BOOK}#{code}", "workbook_row_missing",
                                  period=self.survey.code)
                return False
            if not row:
                return True                     # not asked in this survey (UBAR outside Q3)
        cells = [self._cell(code, column, value) for column, value in row.items()
                 if self._served(code, column)]
        read = unit(code, self.printed) and all(self._in_print(code, cell) for cell in cells)
        if checked and not read:
            self.recorder.gap(f"{self.pdf.locator}#{code}", "printed_row_not_read",
                              period=self.survey.code)
            return False
        results = [self._record(code, cell, checked) for cell in cells]     # every cell, no early stop
        self._actuals(code)
        return all(results)

    def _side_row_missing(self, code: str) -> bool:
        """The survey's row is missing from RECESS's mean file, or from the selected probability
        file whose bins the release prints for the variable."""
        if code == "RECESS":
            return self.survey not in self.sources.recess_mean
        name = PROBABILITY_OF.get(code)
        return (name in self.sources.probabilities
                and self.survey not in self.sources.probabilities[name]
                and any(key[0] == name for key in self.printed.bins))

    def _served(self, code: str, column: str) -> bool:
        """Column 1 is the panel's view of the quarter before the survey: served only where the
        release prints that quarter as a forecast (2025Q4), never in place of an actual."""
        return (column != "1" or code == "RECESS"
                or ("level", code, self.survey.quarter_at(-1)) in self.printed.cells)

    def _cell(self, code: str, column: str, value: float | None) -> Cell:
        target, horizon = target_of(self.survey, code, column)
        cell = Cell(column, target, horizon, value)
        for sheet, (owner, measure) in GROWTH_SHEETS.items():
            if owner != code or column == "1":
                continue
            # Quarterly rates come from the workbook; no workbook holds the annual ones, so the
            # printed Table Two number is their first print.
            setattr(cell, measure, self.sources.growth[sheet].get(self.survey, {}).get(column)
                    if horizon == "quarterly"
                    else as_number(self.printed.cells.get((measure, code, target))))
        if code == "RECESS":
            cell.mean = self.sources.recess_mean[self.survey][int(column) - 1]
        if horizon == "annual" and (block := self._bin_block(code, target)) is not None:
            labels = self.printed.bins.get((PROBABILITY_OF[code], int(target)), ())
            if len(labels) == len(block):       # else _in_print fails the variable
                cell.probabilities = [[label, value]
                                      for (label, _), value in zip(labels, block, strict=True)]
        return cell

    def _bin_block(self, code: str, target: str) -> list[float | None] | None:
        """The workbook's mean bins for one target year, or None when its probability file is not
        selected or holds no block for that year."""
        name = PROBABILITY_OF.get(code)
        row = self.sources.probabilities.get(name, {}).get(self.survey) if name else None
        position = int(target) - self.survey.year
        if row is None or position >= BIN_YEARS[name]:
            return None
        width, rest = divmod(len(row), BIN_YEARS[name])
        if rest:
            raise ValueError(f"Mean_{name}_Level.xlsx: {len(row)} bins for {BIN_YEARS[name]} years")
        return row[position * width:(position + 1) * width]

    def _in_print(self, code: str, cell: Cell) -> bool:
        """Every value of the cell the release prints was found in it: a parse miss is never
        taken for "not printed"."""
        keys = [("level", code, cell.target)]
        if code == "RECESS":
            keys.append(("mean", code, cell.target))
        if cell.column != "1":                  # Table Two has no column for the jump-off quarter
            keys += [(measure, code, cell.target) for owner, measure in GROWTH_SHEETS.values()
                     if owner == code]
        if any(key not in self.printed.cells for key in keys):
            return False
        return cell.horizon != "annual" or cell.probabilities is not None \
            or self._bin_block(code, cell.target) is None

    def _differences(self, code: str, cell: Cell) -> list[str]:
        """The measures whose workbook values do not round to the printed ones."""
        printed = self.printed.cells
        values = {"level": cell.value, "growth": cell.growth,
                  "avg_monthly_change": cell.avg_monthly_change, "mean": cell.mean}
        differ = [measure for measure, value in values.items()
                  if (measure, code, cell.target) in printed
                  and not matches_print(value, printed[(measure, code, cell.target)])]
        if cell.probabilities is not None:
            shown = self.printed.bins[(PROBABILITY_OF[code], int(cell.target))]
            if not all(matches_print(value, text)
                       for (_, value), (_, text) in zip(cell.probabilities, shown, strict=True)):
                differ.append("probabilities")
        return differ

    def _record(self, code: str, cell: Cell, checked: bool) -> bool:
        """Emit the cell's Record (two where an erratum changed it), or its Gap; False when the
        workbook differs from the print, explained by an erratum or not."""
        flag = None if checked else "not_in_printed_tables"
        book = RECESS_MEDIAN if code == "RECESS" else LEVEL_BOOK
        differ = self._differences(code, cell) if checked else []
        erratum = self.errata.get((code, cell.target))
        if not differ:
            self._emit(code, cell, PRINTED, self.opened, self.sources.captures[book], flag)
            return True
        if erratum is None:
            self.recorder.gap(f"{book}#{code}|{cell.target}",
                              f"workbook_differs_from_print:{','.join(differ)}",
                              period=self.survey.code)
            return False
        # The erratum's cell: the printed numbers at the release, the workbook's at the erratum.
        first = Cell(**vars(cell))
        for measure in differ:
            if measure == "probabilities":
                shown = self.printed.bins[(PROBABILITY_OF[code], int(cell.target))]
                first.probabilities = [[label, as_number(text)] for label, text in shown]
            else:
                setattr(first, "value" if measure == "level" else measure,
                        as_number(self.printed.cells[(measure, code, cell.target)]))
        self._emit(code, first, PRINTED, self.opened, self.pdf, flag)
        if cell.horizon == "annual":
            # The printed annual growth belongs to the printed level, and nobody published one for
            # the corrected level: the later version carries none.
            cell.growth = cell.avg_monthly_change = None
        self._emit(code, cell, erratum.posted.isoformat(), end_of_day(erratum.posted, ZONE),
                   self.sources.captures[book], flag, native_order=1)
        return False

    def _actuals(self, code: str) -> None:
        """The actuals the release prints (the quarter and the year before the survey), from the
        PDF, never the workbook's column 1. An actual printed N.A. is no Record."""
        interpolated = INTERPOLATED_ACTUALS.get(self.survey, frozenset())
        for (measure, owner, target), text in self.printed.cells.items():
            if measure == "actual" and owner == code and text != "N.A.":
                cell = Cell("", target, "quarterly" if ":" in target else "annual", float(text))
                flag = "interpolated_jump_off" if (code, target) in interpolated else None
                self._emit(code, cell, PRINTED, self.opened, self.pdf, flag,
                           kind="actual_as_printed")

    def _emit(self, code: str, cell: Cell, revision: str, opened: datetime,
              capture: CapturedArtifact, flag: str | None, *, kind: str | None = None,
              native_order: int = 0) -> None:
        variable = VARIABLES[code]
        if kind is None:
            values = (cell.value, cell.growth, cell.avg_monthly_change, cell.mean)
            kind = "forecast" if any(value is not None for value in values) else "missing"
        if kind == "missing":
            flag = flag or "not_published"
        key = f"{self.survey.code}|{code}|{cell.target}"
        if revision == PRINTED:
            evidence = f"{self.dates.url}#survey={self.survey.code};rule=end-of-release-day-{ZONE}"
        else:
            evidence = (f"{ERRATA_URL}#survey={self.survey.code};erratum={revision};"
                        f"rule=end-of-erratum-day-{ZONE}")
        growth_label = None
        if cell.growth is not None:
            growth_label = f"{variable.label}, % change " + (
                "at an annual rate from the quarter before" if cell.horizon == "quarterly"
                else "of the annual average from the year before")
        self.recorder.record(Record(
            record_id=f"{SOURCE_ID}:{key}:{revision}", source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=key, vintage_key=revision, native_order=native_order, available_at=opened,
            availability=AvailabilityEvidence(
                "day", "source_declared_time", f"{evidence};variable={code};target={cell.target}",
                ZONE),
            # The kind decides the row's vertical (SPEC: forecasts for every row but an actual
            # the release printed).
            payload_kind="history" if kind == "actual_as_printed" else "forecast",
            payload={"survey": self.survey.label, "variable": code, "label": variable.label,
                     "target_period": cell.target, "horizon": cell.horizon, "value": cell.value,
                     "unit": unit(code, self.printed), "growth": cell.growth,
                     "growth_label": growth_label, "avg_monthly_change": cell.avg_monthly_change,
                     "mean": cell.mean, "probabilities": cell.probabilities, "kind": kind,
                     "revision": revision, "flag": flag},
            provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
            observed_at=at_local(date(self.survey.year, 3 * self.survey.quarter - 2, 1),
                                 datetime.min.time(), ZONE),
        ))
