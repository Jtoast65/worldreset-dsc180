"""Philadelphia Fed Survey of Professional Forecasters: one layer of median forecasts (see README.md).

One Record per survey x variable x target period. Values come from the Philadelphia Fed's
workbooks (``medianLevel.xlsx``, ``medianGrowth.xlsx`` and the ``Mean_PR<VAR>_Level.xlsx``
probability files); each survey's release PDF is the proof. Every workbook value, rounded to the
decimals the PDF prints, must equal the printed number. A mismatch fails closed (a Gap, no
Record) unless an erratum in ``ERRATA`` names that survey and variable: then the printed number
is the first print, visible at the survey's release, and the workbook value is a later version
at the end of the erratum's day (New York). A selection names a range of surveys:

    {"first_survey": "2025Q1", "last_survey": "2025Q1", "probabilities": ["PRGDP"]}

Raw captures under raw_root: ``spf-release-dates.txt``, ``medianLevel.xlsx``,
``medianGrowth.xlsx``, ``Mean_<PR...>_Level.xlsx`` for each name in ``probabilities``, and
``pdf/spfq<q><yy>.pdf`` for each survey (the first print: for 2017Q1-2022Q2 the first Wayback
copy, since the live PDFs were re-saved in May 2022).

The workbooks' ``<VAR>1`` column is the panel's median view of the quarter before the survey,
not the actual the PDF prints, so it is never served; the printed actual is a Record of kind
``actual_as_printed`` with the value read from the PDF. ``#N/A`` and empty cells are Records of
kind ``missing``, never filled.
"""

from __future__ import annotations

import io
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "spf"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "spf-v2"      # raise it whenever a parsing or time rule changes
ZONE = "America/New_York"
LICENSE_TAG = "frb-philadelphia:public-data-with-attribution:attribution"
RELEASE_DATES = "spf-release-dates.txt"
LEVEL_BOOK, GROWTH_BOOK = "medianLevel.xlsx", "medianGrowth.xlsx"
PRINTED = "printed"

# Errata posted inside the window (spf-errata.pdf). Each names the survey and the variables
# (workbook sheet names, or a probability file's name) whose workbook values it changed, and the
# target years whose probabilities it moved.
# Erratum of 2025-05-16: one forecaster's 2025Q1 real GDP level was removed (the median moved
# from 25291 to 25297.09) and the real GDP probabilities for 2027-2028 moved.
ERRATA: tuple[dict[str, Any], ...] = (
    {"survey": "2025Q1", "posted": date(2025, 5, 16), "variables": frozenset({"RGDP", "PRGDP"}),
     "probability_years": frozenset({2027, 2028})},
)

# Readable labels; a workbook sheet not named here fails closed (Gap unknown_variable).
# (label of the level, unit, label of the printed growth rate or None)
VARIABLES: dict[str, tuple[str, str, str | None]] = {
    "NGDP": ("Nominal GDP", "$ billions, SAAR", "Nominal GDP, % change, annual rate"),
    "PGDP": ("GDP price index", "index", "GDP price index inflation, % change, annual rate"),
    "CPROF": ("Corporate profits after tax", "$ billions, SAAR",
              "Corporate profits after tax, % change, annual rate"),
    "UNEMP": ("Unemployment rate", "percent", None),
    "EMP": ("Nonfarm payroll employment", "thousands",
            "Nonfarm payroll employment, % change, annual rate"),
    "INDPROD": ("Industrial production index", "index",
                "Industrial production, % change, annual rate"),
    "HOUSING": ("Housing starts", "millions, annual rate", "Housing starts, % change, annual rate"),
    "TBILL": ("3-month Treasury bill rate", "percent", None),
    "TBOND": ("10-year Treasury bond rate", "percent", None),
    "BOND": ("Moody's Aaa corporate bond yield", "percent", None),
    "BAABOND": ("Moody's Baa corporate bond yield", "percent", None),
    "RGDP": ("Real GDP", "chained $ billions, SAAR", "Real GDP, % change, annual rate"),
    "RCONSUM": ("Real personal consumption expenditures", "chained $ billions, SAAR",
                "Real consumption, % change, annual rate"),
    "RNRESIN": ("Real nonresidential fixed investment", "chained $ billions, SAAR",
                "Real nonresidential fixed investment, % change, annual rate"),
    "RRESINV": ("Real residential fixed investment", "chained $ billions, SAAR",
                "Real residential fixed investment, % change, annual rate"),
    "RFEDGOV": ("Real federal government consumption and investment", "chained $ billions, SAAR",
                "Real federal government C&I, % change, annual rate"),
    "RSLGOV": ("Real state and local government consumption and investment",
               "chained $ billions, SAAR", "Real state and local government C&I, % change, annual rate"),
    "RCBI": ("Real change in private inventories", "chained $ billions, SAAR", None),
    "REXPORT": ("Real net exports", "chained $ billions, SAAR", None),
    "CPI": ("CPI inflation rate", "percent, annual rate", None),
    "CORECPI": ("Core CPI inflation rate", "percent, annual rate", None),
    "PCE": ("PCE inflation rate", "percent, annual rate", None),
    "COREPCE": ("Core PCE inflation rate", "percent, annual rate", None),
    "CPI5YR": ("CPI inflation, average over the next 5 years", "percent", None),
    "CPI10": ("CPI inflation, average over the next 10 years", "percent", None),
    "PCE5YR": ("PCE inflation, average over the next 5 years", "percent", None),
    "PCE10": ("PCE inflation, average over the next 10 years", "percent", None),
    "RECESS": ("Probability of a decline in real GDP", "percent probability", None),
}
LONG_TERM = {"CPI5YR": "next 5 years", "CPI10": "next 10 years", "PCE5YR": "next 5 years",
             "PCE10": "next 10 years"}

# The probability files and the level variable whose annual rows carry their mean bins.
PROBABILITY_VARIABLES = {"PRGDP": "RGDP", "PRUNEMP": "UNEMP", "PRPGDP": "PGDP",
                         "PRCCPI": "CORECPI", "PRCPCE": "COREPCE"}
# Bin eras: (first survey, last survey, bin labels from the highest bin down, target years per
# survey). A survey outside every listed era gets a Gap ``bin_labels_unknown``, never guessed
# labels. Fill from the SPF documentation's bin tables and check against the printed tables.
BIN_ERAS: dict[str, list[tuple[str, str, tuple[str, ...], int]]] = {name: [] for name in
                                                                     PROBABILITY_VARIABLES}

# Rows of the PDF's tables, matched by name (the tables renumber; rows are found by name too).
PDF_NAMES: tuple[tuple[str, str], ...] = (
    (r"^REAL GDP\b|^REAL GROSS DOMESTIC", "RGDP"),
    (r"^GDP PRICE INDEX|^GDP CHAIN.WEIGHTED PRICE", "PGDP"),
    (r"^(NOMINAL )?GROSS DOMESTIC PRODUCT|^NOMINAL GDP|^GDP\b", "NGDP"),
    (r"^CORPORATE PROFITS", "CPROF"),
    (r"^UNEMPLOYMENT RATE", "UNEMP"),
    (r"^(NONFARM )?PAYROLL EMPLOYMENT|^EMPLOYMENT", "EMP"),
    (r"^INDUSTRIAL PRODUCTION", "INDPROD"),
    (r"^(NEW PRIVATE )?HOUSING STARTS", "HOUSING"),
    (r"^3.MONTH TREASURY|^THREE.MONTH TREASURY|^TREASURY BILL", "TBILL"),
    (r"^10.YEAR TREASURY|^TEN.YEAR TREASURY|^TREASURY BOND", "TBOND"),
    (r"^AAA CORPORATE|^MOODY'?S AAA|^CORPORATE AAA", "BOND"),
    (r"^BAA CORPORATE|^MOODY'?S BAA|^CORPORATE BAA", "BAABOND"),
    (r"^REAL PERSONAL CONSUMPTION|^REAL CONSUMPTION", "RCONSUM"),
    (r"^REAL NONRESIDENTIAL", "RNRESIN"),
    (r"^REAL RESIDENTIAL", "RRESINV"),
    (r"^REAL FEDERAL", "RFEDGOV"),
    (r"^REAL STATE", "RSLGOV"),
    (r"^REAL CHANGE IN (PRIVATE )?INVENTOR", "RCBI"),
    (r"^REAL NET EXPORTS", "REXPORT"),
    (r"^CORE CPI|^CPI EXCLUDING", "CORECPI"),
    (r"^CPI\b|^CONSUMER PRICE INDEX", "CPI"),
    (r"^CORE PCE|^PCE EXCLUDING", "COREPCE"),
    (r"^PCE\b|^PCE PRICE", "PCE"),
)
NUMBER = r"-?\d+(?:\.\d+)?|N\.A\."


@dataclass(frozen=True)
class Survey:
    year: int
    quarter: int

    @classmethod
    def parse(cls, text: str) -> Survey:
        match = re.fullmatch(r"(\d{4}):?Q([1-4])", text.strip().upper())
        if not match:
            raise ValueError(f"not a survey quarter: {text!r}")
        return cls(int(match.group(1)), int(match.group(2)))

    @property
    def index(self) -> int:
        return self.year * 4 + self.quarter - 1

    @property
    def label(self) -> str:
        return f"{self.year}:Q{self.quarter}"

    @property
    def code(self) -> str:
        return f"{self.year}Q{self.quarter}"

    def quarter_at(self, offset: int) -> str:
        n = self.index + offset
        return f"{n // 4}:Q{n % 4 + 1}"

    def pdf_name(self) -> str:
        return f"pdf/spfq{self.quarter}{self.year % 100:02d}.pdf"


def selected_surveys(selection: Mapping[str, Any]) -> list[Survey]:
    first, last = Survey.parse(selection["first_survey"]), Survey.parse(selection["last_survey"])
    if last.index < first.index:
        raise ValueError("last_survey is before first_survey")
    return [Survey(n // 4, n % 4 + 1) for n in range(first.index, last.index + 1)]


def release_dates(text: str) -> dict[Survey, date]:
    """News Release Dates per survey from ``spf-release-dates.txt`` (year printed once per block)."""
    dates: dict[Survey, date] = {}
    year = None
    for line in text.splitlines():
        match = re.match(r"^\s*(?:(\d{4})\s+)?Q([1-4])\s+\S+\s+(\d{1,2})/(\d{1,2})/(\d{2})\**\s*$",
                         line)
        if match:
            year = int(match.group(1)) if match.group(1) else year
            if year is None:
                continue
            yy = int(match.group(5))
            dates[Survey(year, int(match.group(2)))] = date(
                2000 + yy if yy < 60 else 1900 + yy, int(match.group(3)), int(match.group(4)))
    return dates


def workbook_target(survey: Survey, sheet: str, suffix: str) -> tuple[str, str] | None:
    """(target period, horizon) of a workbook column suffix; None for a column never served.

    Levels and growth: 1..6 are the quarters -1..+4 from the survey quarter (1 is the panel's
    view of the last quarter, never served), A..D the survey year +0..+3. RECESS1..5 are the
    survey quarter and the next four.
    """
    if sheet == "RECESS":
        return (survey.quarter_at(int(suffix) - 1), "quarterly") if suffix in "12345" else None
    if suffix in "23456":
        return survey.quarter_at(int(suffix) - 2), "quarterly"
    if suffix in "ABCD":
        return str(survey.year + "ABCD".index(suffix)), "annual"
    return None


def read_workbook(path: Path, *, growth: bool) -> dict[str, dict[Survey, dict[str, Any]]]:
    """{sheet: {survey: {column suffix: value}}} from a median workbook."""
    import openpyxl

    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out: dict[str, dict[Survey, dict[str, Any]]] = {}
    for sheet in book.worksheets:
        rows = list(sheet.iter_rows(values_only=True))
        if not rows or [str(c).upper() for c in rows[0][:2]] != ["YEAR", "QUARTER"]:
            raise ValueError(f"unrecognised header in {path.name}:{sheet.title}")
        name = sheet.title.strip().upper()
        columns: list[str | None] = []
        for head in rows[0][2:]:
            text = str(head or "").strip().upper()
            if growth and text.startswith("D"):
                text = text[1:]
            if name in LONG_TERM and text == name:
                columns.append("LT")
            elif text.startswith(name) and len(text) == len(name) + 1:
                columns.append(text[-1])
            else:
                columns.append(None)
        table = out.setdefault(name, {})
        for row in rows[1:]:
            if row[0] is None or row[1] is None:
                continue
            values = {suffix: cell for suffix, cell in zip(columns, row[2:]) if suffix}
            table[Survey(int(row[0]), int(row[1]))] = values
    return out


def number(cell: Any) -> float | None:
    """A workbook cell as a number; ``#N/A`` or empty is None (missing, never filled)."""
    if cell is None or (isinstance(cell, str) and cell.strip().upper() in {"", "#N/A", "N.A."}):
        return None
    value = float(cell)
    return None if math.isnan(value) else value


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


# ---------------------------------------------------------------- the release PDF

def pdf_text(path: Path) -> list[str]:
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(path.read_bytes()))
    lines: list[str] = []
    for page in reader.pages:
        lines.extend(page.extract_text(extraction_mode="layout").splitlines())
    return lines


def table_kind(title: str) -> str | None:
    """Which printed table a title names: levels, growth or price indicators (never the number)."""
    title = title.upper()
    if "PRICE INDICATORS" in title or "INFLATION" in title and "MEDIAN" in title:
        return "level"
    if "MACROECONOMIC INDICATORS" in title or "REAL GDP AND ITS COMPONENTS" in title:
        return "growth" if re.search(r"PERCENT(AGE)? CHANGE|GROWTH RATE", title) else "level"
    return None


def pdf_code(name: str) -> str | None:
    name = re.sub(r"\s+", " ", name.strip(" *").upper())
    for pattern, code in PDF_NAMES:
        if re.search(pattern, name):
            return code
    return None


def printed_tables(lines: list[str]) -> dict[tuple[str, str, str], str]:
    """{(kind, variable, target period): printed number} from every table the title names.

    A table is a ``TABLE <NUMBER>`` line, its title on the next lines, a line of years and a line
    of periods (``Q1``..``Q4``, ``ANNUAL``) that names ``FORECASTERS``, then numbered rows. The
    first quarterly and first annual columns are the printed actuals (kind ``actual``).
    """
    printed: dict[tuple[str, str, str], str] = {}
    for start, line in enumerate(lines):
        if not re.fullmatch(r"\s*TABLE [A-Z]+\s*", line):
            continue
        title = " ".join(text.strip() for text in lines[start + 1:start + 4])
        kind = table_kind(title)
        if kind is None:
            continue
        header = next((k for k in range(start + 1, min(start + 15, len(lines)))
                       if "FORECASTERS" in lines[k] and re.search(r"Q[1-4]|ANNUAL", lines[k])), None)
        if header is None:
            continue
        years = re.findall(r"\b\d{4}\b", lines[header - 1])
        periods = re.findall(r"Q[1-4]|ANNUAL", lines[header])
        if len(years) != len(periods):
            continue
        targets: list[tuple[str, bool]] = []
        seen_q = seen_a = False
        for year, period in zip(years, periods):
            if period == "ANNUAL":
                targets.append((year, not seen_a))
                seen_a = True
            else:
                targets.append((f"{year}:{period}", not seen_q))
                seen_q = True
        for row in lines[header + 1:]:
            if re.match(r"^\s*TABLE [A-Z]+\s*$", row):
                break
            match = re.match(r"^\s*\d+\.\s+(.+?)\s{2,}(\d+)\s+((?:(?:" + NUMBER + r")\s*)+)$", row)
            if not match:
                continue
            code = pdf_code(match.group(1))
            values = re.findall(NUMBER, match.group(3))
            if code is None or len(values) != len(targets):
                continue
            for (target, actual), value in zip(targets, values):
                printed[(f"actual_{kind}" if actual else kind, code, target)] = value
    return printed


# ---------------------------------------------------------------- the Adapter

class SpfAdapter:
    """Read the workbooks, check them against each survey's release PDF, emit one Record per
    survey x variable x target period (and a later version where an erratum changed a cell)."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.surveys = selected_surveys(self.selection)

    def run(self, *, run_id: str) -> AdapterRun:
        last = self.surveys[-1]
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=last.code)
        try:
            dates_capture = recorder.load(RELEASE_DATES)
            released = release_dates(dates_capture.path.read_bytes().decode("latin-1"))
            level_capture = recorder.load(LEVEL_BOOK)
            levels = read_workbook(level_capture.path, growth=False)
            growth_capture = recorder.load(GROWTH_BOOK)
            growths = read_workbook(growth_capture.path, growth=True)
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(None, f"capture_unavailable:{type(error).__name__}", period=self.surveys[0].code)
            return recorder.finish()
        recorder.window({s.code: end_of_day(released[s], ZONE) for s in self.surveys if s in released})
        bins = self._probabilities(recorder)
        for survey in self.surveys:
            if survey not in released:
                recorder.gap(RELEASE_DATES, "release_date_unknown", period=survey.code)
                continue
            try:
                pdf = recorder.load(survey.pdf_name())
                printed = printed_tables(pdf_text(pdf.path))
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(survey.pdf_name(), f"pdf_unavailable:{type(error).__name__}",
                             period=survey.code)
                continue
            self._survey(recorder, survey, released[survey], printed, pdf,
                         (levels, level_capture), (growths, growth_capture), bins)
        return recorder.finish()

    def _probabilities(self, recorder: RunRecorder) -> dict[str, tuple[CapturedArtifact, Any]]:
        out: dict[str, tuple[CapturedArtifact, Any]] = {}
        for name in self.selection.get("probabilities", []):
            filename = f"Mean_{name}_Level.xlsx"
            try:
                capture = recorder.load(filename)
                out[PROBABILITY_VARIABLES[name]] = (capture, read_probabilities(capture.path, name))
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(filename, f"capture_unavailable:{type(error).__name__}",
                             period=self.surveys[0].code)
        return out

    def _survey(self, recorder: RunRecorder, survey: Survey, released: date,
                printed: dict[tuple[str, str, str], str], pdf: CapturedArtifact,
                levels: tuple[dict, CapturedArtifact], growths: tuple[dict, CapturedArtifact],
                bins: dict[str, tuple[CapturedArtifact, Any]]) -> None:
        opened = end_of_day(released, ZONE)
        erratum = {name: e for e in ERRATA if e["survey"] == survey.code for name in e["variables"]}
        level_book, level_capture = levels
        growth_book, growth_capture = growths
        for sheet in sorted(level_book):
            row = level_book[sheet].get(survey)
            if row is None:
                continue
            if sheet not in VARIABLES:
                recorder.gap(f"{level_capture.locator}#{sheet}", "unknown_variable", period=survey.code)
                continue
            growth_row = growth_book.get(sheet, {}).get(survey, {})
            for target, level, growth in self._actuals(survey, sheet, printed):
                recorder.record(make_record(survey, sheet, target, "quarterly", level, growth, None,
                                            PRINTED, opened, pdf, kind="actual_as_printed"))
            for suffix in sorted(row):
                if sheet in LONG_TERM:
                    if suffix != "LT":
                        continue
                    target, horizon = LONG_TERM[sheet], "long-term"
                else:
                    located = workbook_target(survey, sheet, suffix)
                    if located is None:
                        continue
                    target, horizon = located
                value, growth = number(row[suffix]), number(growth_row.get(suffix))
                checks = [("level", value, level_capture)]
                if growth_row:
                    checks.append(("growth", growth, growth_capture))
                first: dict[str, float | None] = {"level": value, "growth": growth}
                revised = False
                failed = False
                for check, cell, capture in checks:
                    shown = printed.get((check, sheet, target))
                    if shown is None or matches_print(cell, shown):
                        continue
                    if sheet in erratum:
                        first[check] = as_number(shown)
                        revised = True
                    else:
                        recorder.gap(f"{capture.locator}#{sheet}{suffix}", "workbook_differs_from_print",
                                     period=survey.code)
                        failed = True
                if failed:
                    continue
                buckets, bin_flag = self._bins(recorder, survey, sheet, target, horizon, bins)
                name = PROBABILITY_NAME.get(sheet)
                bins_revised = (buckets is not None and name in erratum
                                and int(target) in erratum[name].get("probability_years", ()))
                checked = (sheet, target) in {(code, t) for (_, code, t) in printed}
                flag = None if checked else "not_in_printed_tables"
                if revised or bins_revised:
                    recorder.record(make_record(
                        survey, sheet, target, horizon, first["level"], first["growth"],
                        None if bins_revised else buckets, PRINTED, opened, pdf, flag=flag
                        if not bins_revised else "probabilities_first_print_not_read"))
                    when = erratum[sheet if sheet in erratum else name]["posted"]
                    recorder.record(make_record(
                        survey, sheet, target, horizon, value, growth, buckets, when.isoformat(),
                        end_of_day(when, ZONE), level_capture, flag=bin_flag or flag, native_order=1))
                else:
                    recorder.record(make_record(survey, sheet, target, horizon, value, growth, buckets,
                                                PRINTED, opened, level_capture, flag=bin_flag or flag))

    def _actuals(self, survey: Survey, sheet: str,
                 printed: dict[tuple[str, str, str], str]
                 ) -> Iterable[tuple[str, float | None, float | None]]:
        """The printed actual of the quarter before the survey (never the workbook's ``<VAR>1``):
        the level and, where Table Two prints it, its growth rate."""
        target = survey.quarter_at(-1)
        level = printed.get(("actual_level", sheet, target))
        growth = printed.get(("actual_growth", sheet, target))
        if level is not None or growth is not None:
            yield target, as_number(level), as_number(growth)

    def _bins(self, recorder: RunRecorder, survey: Survey, sheet: str, target: str, horizon: str,
              bins: dict[str, tuple[CapturedArtifact, Any]]) -> tuple[list[list[Any]] | None, str | None]:
        if horizon != "annual" or sheet not in bins:
            return None, None
        capture, table = bins[sheet]
        name = PROBABILITY_NAME[sheet]
        era = next((e for e in BIN_ERAS[name] if Survey.parse(e[0]).index <= survey.index
                    <= Survey.parse(e[1]).index), None)
        row = table.get(survey)
        if row is None:
            return None, None
        if era is None:
            recorder.gap(f"{capture.locator}#{name}", "bin_labels_unknown", period=survey.code)
            return None, "probabilities_not_served"
        labels, years = era[2], era[3]
        position = int(target) - survey.year
        if not 0 <= position < years:
            return None, None
        width = len(labels)
        cells = row[position * width:(position + 1) * width]
        if len(cells) != width:
            recorder.gap(f"{capture.locator}#{name}", "bin_count_differs_from_era", period=survey.code)
            return None, "probabilities_not_served"
        return [[label, number(cell)] for label, cell in zip(labels, cells)], None


PROBABILITY_NAME = {level: name for name, level in PROBABILITY_VARIABLES.items()}


def read_probabilities(path: Path, name: str) -> dict[Survey, list[Any]]:
    """{survey: [bin cells in column order]} from a ``Mean_<name>_Level.xlsx`` file."""
    import openpyxl

    sheet = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
    rows = list(sheet.iter_rows(values_only=True))
    if not rows or [str(c).upper() for c in rows[0][:2]] != ["YEAR", "QUARTER"]:
        raise ValueError(f"unrecognised header in {path.name}")
    columns = [i for i, head in enumerate(rows[0]) if str(head or "").upper().startswith(name)]
    return {Survey(int(r[0]), int(r[1])): [r[i] for i in columns] for r in rows[1:]
            if r[0] is not None and r[1] is not None}


def make_record(survey: Survey, variable: str, target: str, horizon: str, value: float | None,
                growth: float | None, buckets: list[list[Any]] | None, revision: str,
                opened: datetime, capture: CapturedArtifact, *, kind: str | None = None,
                flag: str | None = None, native_order: int = 0) -> Record:
    label, unit, growth_label = VARIABLES[variable]
    kind = kind or ("forecast" if value is not None or growth is not None else "missing")
    if value is None and growth is None:
        flag = flag or "not_published"
    key = f"{survey.code}|{variable}|{target}"
    reference = (f"{capture.url}#survey={survey.code};variable={variable};target={target};"
                 + ("rule=end-of-release-day-America/New_York" if revision == PRINTED
                    else f"rule=end-of-erratum-day-America/New_York;erratum={revision}"))
    return Record(
        record_id=f"{SOURCE_ID}:{key}:{revision}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=key, vintage_key=revision, native_order=native_order,
        available_at=opened,
        availability=AvailabilityEvidence("day", "source_declared_time", reference, ZONE),
        payload_kind="median_forecast",
        payload={"survey": survey.label, "variable": variable, "label": label,
                 "target_period": target, "horizon": horizon, "value": value, "unit": unit,
                 "growth": growth, "growth_label": growth_label if growth is not None else None,
                 "probabilities": buckets, "kind": kind, "revision": revision, "flag": flag},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        observed_at=at_local(date(survey.year, 3 * survey.quarter - 2, 1), datetime.min.time(), ZONE),
    )
