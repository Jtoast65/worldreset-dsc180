"""Philadelphia Fed SPF on real captures: the sample in samples/spf/ (survey 2025Q1, its release
PDF and the workbooks as served on 2026-11-11..13) and the table pages of the 2025Q4 release
(``spf_releases/spfq425-table-pages.pdf``: pages 10 to 17 of spfq425.pdf, unchanged).

Edits to a copy of the sample stand for what the files could later hold: a workbook value that no
longer matches its print, a changed workbook header, a release-date list captured before a
survey's line was added.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pypdf
import pytest

from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.sas_workbook import read_sheet, sheet_names
from worldreset.adapters.spf import adapter as spf_adapter
from worldreset.adapters.spf.acquire import choose_print, whole_pdf
from worldreset.adapters.spf.adapter import SpfAdapter
from worldreset.adapters.spf.release_pdf import PdfDates, pdf_lines, read_release
from worldreset.adapters.wayback import CdxRow
from worldreset.core.models import AdapterRun, Record

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "spf"
Q4_2025_PAGES = Path(__file__).parent / "spf_releases" / "spfq425-table-pages.pdf"
RELEASE = datetime(2025, 2, 15, 4, 59, 59, 999999, tzinfo=UTC)      # end of 2025-02-14, New York
ERRATUM = datetime(2025, 5, 17, 3, 59, 59, 999999, tzinfo=UTC)      # end of 2025-05-16, New York


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample, copied under ``raw_root``; its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((raw_root / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: forecasts, actuals, the erratum's two versions."""
    return list(_run(tmp_path).records)


def _run(raw_root: Path, **selection: Any) -> AdapterRun:
    chosen = write_sample(raw_root) | selection
    return SpfAdapter(raw_root, chosen).run(run_id="test")


def _versions(run: AdapterRun) -> dict[tuple[str, str], dict[str, Any]]:
    return {(record.logical_key, record.vintage_key): record.payload for record in run.records}


def _rerun(raw_root: Path) -> AdapterRun:
    """The Adapter over a copy of the sample edited in place, with the sample's selection."""
    selection = json.loads((raw_root / "selection.json").read_text())
    return SpfAdapter(raw_root, selection).run(run_id="t")


def _replace(raw_root: Path, name: str, edit: Any) -> None:
    """Replace a Raw capture's bytes with ``edit(bytes)``, keeping its URL."""
    prior = load_capture(raw_root, name)
    body = edit(prior.path.read_bytes())
    prior.path.unlink()
    prior.path.with_name(prior.path.name + ".capture.json").unlink()
    record_capture(raw_root, name, prior.requested_url, body, captured_at=prior.captured_at)


def _edit_member(body: bytes, member: str, edit: Any) -> bytes:
    """An xlsx (a zip) with one member's text rewritten."""
    source, target = zipfile.ZipFile(io.BytesIO(body)), io.BytesIO()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as rewritten:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == member:
                data = edit(data.decode()).encode()
            rewritten.writestr(item, data)
    return target.getvalue()


# ---------------------------------------------------------------- what the release prints

def test_the_release_is_read_by_title_and_each_tables_own_header() -> None:
    """Regression: the reader missed Table Two (its columns read "Q4 2024 / TO / Q1 2025"), eight
    row names and the long-term tables, so a third of the Records went unchecked."""
    printed = read_release(pdf_lines((SAMPLE / "pdf" / "spfq125.pdf").read_bytes()))
    cells = printed.cells
    assert cells[("growth", "RGDP", "2025:Q1")] == "2.5"           # Table Two, quarterly
    assert cells[("growth", "RGDP", "2028")] == "2.0"              # Table Two, "2027 TO 2028"
    assert cells[("growth", "EMP", "2025")] == "1.1"               # "(PERCENT CHANGE)"
    assert cells[("avg_monthly_change", "EMP", "2025:Q2")] == "144.4"
    assert cells[("level", "RCONSUM", "2025:Q1")] == "16389.7"     # TOTAL CONSUMPTION EXPENDITURE
    assert cells[("level", "CORECPI", "2025:Q1")] == "3.0"         # CORE CONSUMER PRICE INDEX
    assert cells[("level", "SPR_TBOND_TBILL", "2025:Q2")] == "0.23"
    assert cells[("level", "CPI10", "2025-2034")] == "2.30"
    assert cells[("level", "CPI05YF05", "2030-2034")] == "2.21"    # "FOLLOWING 5 YEARS"
    assert cells[("level", "RGDP10", "2025-2034")] == "2.10"
    assert cells[("level", "RECESS", "2025:Q1")] == "5.00"            # MEDIAN PROBABILITY
    assert cells[("mean", "RECESS", "2026:Q1")] == "23.66"            # MEAN PROBABILITY
    assert cells[("actual", "RGDP", "2024:Q4")] == "23531"
    assert cells[("actual", "RGDP", "2024")] == "23302"
    assert printed.bins[("PRGDP", 2028)][0] == ("9.0 PERCENT OR MORE", "0.09")
    assert len(printed.bins[("PRGDP", 2028)]) == 11 and len(printed.bins[("PRUNEMP", 2025)]) == 10
    assert printed.units["PGDP"] == printed.units["INDPROD"] == "2017=100"


# Real lines of earlier releases (layout text as pypdf gives it).
TABLE_ONE_2018Q3 = """\
                                                                TABLE ONE
                                                       MAJOR MACROECONOMIC INDICATORS
                                                     MEDIANS OF FORECASTER PREDICTIONS
                                               ACTUAL                 FORECAST                 ACTUAL             FORECAST
                                     NUMBER    ______  ______________________________________  ______  ______________________________
                                       OF       2018    2018    2018    2019    2019    2019    2017    2018    2019    2020    2021
                                  FORECASTERS    Q2      Q3      Q4      Q1      Q2      Q3    ANNUAL  ANNUAL  ANNUAL  ANNUAL  ANNUAL
  ____________________________________________________________________________________________________________________________________
   2. GDP PRICE INDEX                  35    110.52   111.15  111.79  112.42  113.04  113.67   107.75  110.80  113.32    N.A.    N.A.
        (2012=100)
   6. INDUSTRIAL PRODUCTION            31     107.5    108.2   108.9   109.7   110.3   110.8    103.7   107.6   110.5    N.A.    N.                                A.
        (2012=100)
"""


def test_a_split_na_cell_still_reads_and_the_base_year_is_the_printed_one() -> None:
    """Regression: pypdf splits 2018Q3's last INDPROD cell into "N.   A.", and the row was then
    taken for "not printed". The base year under each row moves (2012=100 here, 2017=100 later)."""
    printed = read_release(TABLE_ONE_2018Q3.splitlines())
    assert printed.cells[("level", "INDPROD", "2021")] == "N.A."
    assert printed.cells[("actual", "INDPROD", "2018:Q2")] == "107.5"
    assert printed.units == {"PGDP": "2012=100", "INDPROD": "2012=100"}


# ---------------------------------------------------------------- the Adapter on the sample

def test_every_value_the_release_prints_is_checked(tmp_path: Path) -> None:
    """Regression: 61 of 192 Records a survey were served as ``not_in_printed_tables`` although the
    release prints them. Now only the implied real bill rates go unchecked."""
    run = _run(tmp_path)
    assert run.gaps == ()
    unchecked = {record.payload["variable"] for record in run.records
                 if record.payload["flag"] == "not_in_printed_tables"}
    assert unchecked and all(code.startswith("RR") for code in unchecked)
    assert run.complete_coverage_frontier == RELEASE


def test_the_erratum_gives_the_printed_values_then_the_workbook_values(tmp_path: Path) -> None:
    """The 2025-05-16 erratum changed real GDP for 2028 only: its median and its probability
    bins. Regression: the bins of 2027 were listed as changed too and would have been withheld."""
    run = _run(tmp_path)
    records = {(r.logical_key, r.vintage_key): r for r in run.records}
    first = records[("2025Q1|RGDP|2028", "printed")]
    later = records[("2025Q1|RGDP|2028", "2025-05-16")]
    assert (first.available_at, later.available_at) == (RELEASE, ERRATUM)
    assert (first.payload["value"], later.payload["value"]) == (25291.0, 25297.0925)
    assert first.payload["probabilities"][2] == ["5.5 TO 6.9 PERCENT", 0.68]      # as printed
    assert later.payload["probabilities"][2] == ["5.5 TO 6.9 PERCENT", 0.7159]    # the workbook
    # The printed annual growth belongs to the printed level; none was published for the new one.
    assert (first.payload["growth"], later.payload["growth"]) == (2.0, None)
    assert first.provenance["raw_locator"] == "pdf/spfq125.pdf"
    assert ("2025Q1|RGDP|2027", "2025-05-16") not in records
    assert records[("2025Q1|RGDP|2027", "printed")].payload["probabilities"][2] == \
        ["5.5 TO 6.9 PERCENT", 0.3263]


def test_recess_comes_from_its_own_files_and_matches_the_print(tmp_path: Path) -> None:
    """Regression: RECESS is not a sheet of medianLevel.xlsx and was never emitted."""
    records = _versions(_run(tmp_path))
    first = records[("2025Q1|RECESS|2025:Q1", "printed")]
    last = records[("2025Q1|RECESS|2026:Q1", "printed")]
    assert (first["value"], first["mean"]) == (5.0, 9.7161)
    assert (last["value"], last["mean"]) == (23.0, 23.6635)


def test_annual_and_payroll_growth_are_served(tmp_path: Path) -> None:
    """Regression: annual rows had no growth (no workbook holds it) and payrolls none at all."""
    records = _versions(_run(tmp_path))
    rgdp = records[("2025Q1|RGDP|2026", "printed")]
    assert (rgdp["growth"], rgdp["growth_label"]) == (
        2.2, "Real GDP, % change of the annual average from the year before")
    quarter = records[("2025Q1|EMP|2025:Q2", "printed")]
    assert (quarter["growth"], quarter["avg_monthly_change"]) == (1.0894, 144.4331)
    year = records[("2025Q1|EMP|2025", "printed")]
    assert (year["growth"], year["avg_monthly_change"]) == (1.1, 145.0)


def test_actuals_and_units_are_the_printed_ones(tmp_path: Path) -> None:
    run = _run(tmp_path)
    # A printed actual is history; every other row a forecast, in the forecasts vertical (SPEC).
    assert {(r.payload["kind"], r.payload_kind) for r in run.records} == {
        ("actual_as_printed", "history"), ("forecast", "forecast")}
    records = _versions(run)
    actual = records[("2025Q1|RGDP|2024", "printed")]
    assert (actual["value"], actual["kind"]) == (23302.0, "actual_as_printed")
    assert actual["unit"] == "billions of chained 2017 dollars, SAAR"
    assert records[("2025Q1|PGDP|2025", "printed")]["unit"] == "index, 2017=100"
    # Corporate profits' actual is printed N.A.: no Record rather than an empty one.
    assert ("2025Q1|CPROF|2024:Q4", "printed") not in records


def test_series_added_in_july_2026_never_open_at_earlier_releases(tmp_path: Path) -> None:
    """Leak trap: four forward inflation rates were added with their whole history in July
    2026; served at 2025Q1's release they would be 17 months early."""
    variables = {key.split("|")[1] for key, _ in _versions(_run(tmp_path))}
    assert {"CPI05YF05", "PCE05YF05"} <= variables
    assert not variables & {"CPI02YF03", "PCE02YF03", "CPI07YF03", "PCE07YF03"}


# ---------------------------------------------------------------- fail closed, fail loud

def _cell(path: Path, sheet: str, header: str, year: int, quarter: int) -> tuple[str, str]:
    """(zip member, cell reference) of one cell. These SAS workbooks store the n-th tab as
    ``xl/worksheets/sheet<n>.xml``."""
    rows = read_sheet(path, sheet)
    column = rows[0].index(header)
    row = next(i for i, r in enumerate(rows) if r[:2] == [float(year), float(quarter)])
    letters = ""
    column += 1
    while column:
        column, rest = divmod(column - 1, 26)
        letters = chr(65 + rest) + letters
    return f"xl/worksheets/sheet{sheet_names(path).index(sheet) + 1}.xml", f"{letters}{row + 1}"


def _set_cell(raw_root: Path, book: str, sheet: str, header: str, value: str) -> None:
    """Write ``value`` into 2025Q1's cell under ``header``, as a later correction would."""
    member, ref = _cell(raw_root / book, sheet, header, 2025, 1)
    cell = re.compile(rf'(<c r="{ref}"[^>]*>)<v>[^<]*</v>')
    _replace(raw_root, book, lambda body: _edit_member(
        body, member, lambda xml: cell.sub(rf"\g<1><v>{value}</v>", xml)))


def _drop_row(raw_root: Path, book: str, sheet: str) -> None:
    """Remove 2025Q1's row from one sheet, as a workbook that stops before it."""
    member, ref = _cell(raw_root / book, sheet, "YEAR", 2025, 1)
    row = re.compile(rf'<row r="{ref[1:]}"[^>]*>.*?</row>', re.DOTALL)
    _replace(raw_root, book, lambda body: _edit_member(body, member, lambda xml: row.sub("", xml)))


def test_a_value_that_no_longer_matches_its_print_fails_closed(tmp_path: Path) -> None:
    """A workbook cell no erratum explains is a Gap, and its Record is not served."""
    write_sample(tmp_path)
    sheet, ref = _cell(tmp_path / "medianGrowth.xlsx", "RCONSUM", "drconsum3", 2025, 1)
    cell = re.compile(rf'(<c r="{ref}"[^>]*>)<v>[^<]*</v>')
    _replace(tmp_path, "medianGrowth.xlsx", lambda body: _edit_member(
        body, sheet, lambda xml: cell.sub(r"\g<1><v>9.9</v>", xml)))
    run = _rerun(tmp_path)
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("medianLevel.xlsx#RCONSUM|2025:Q2", "workbook_differs_from_print:growth")]
    assert ("2025Q1|RCONSUM|2025:Q2", "printed") not in _versions(run)
    assert ("2025Q1|RCONSUM|2025:Q3", "printed") in _versions(run)


def test_a_correction_the_print_contradicts_also_stops_the_series_built_from_it(
        tmp_path: Path) -> None:
    """Regression: one corrected answer moves TBILL and the real bill rates computed from it.
    TBILL fails its check against the print; the real bill rates, which no table prints, opened at
    the release with the corrected values. Now they are Gaps too."""
    write_sample(tmp_path)
    _set_cell(tmp_path, "medianLevel.xlsx", "TBILL", "TBILL3", "4.9")
    _set_cell(tmp_path, "medianLevel.xlsx", "RR1_TBILL_CPI", "RR1_TBILL_CPI_3", "2.9")
    run = _rerun(tmp_path)
    tbill = ("medianLevel.xlsx#TBILL|2025:Q2", "workbook_differs_from_print:level")
    rates = {code for code in spf_adapter.DERIVED_FROM if code.startswith("RR")}
    assert {(gap.locator, gap.reason) for gap in run.gaps} == {tbill} | {
        (f"medianLevel.xlsx#{code}", "parent_unconfirmed") for code in rates}
    assert not {r.payload["variable"] for r in run.records} & rates
    # The yield spread is printed, checked on its own, and still matches.
    assert ("2025Q1|SPR_TBOND_TBILL|2025:Q2", "printed") in _versions(run)


@pytest.mark.parametrize(("book", "sheet", "variable"), [
    ("medianLevel.xlsx", "CPI10", "CPI10"),
    ("Mean_RECESS_Level.xlsx", "Mean_Level", "RECESS"),
    ("Mean_PRGDP_Level.xlsx", "Mean_Level", "RGDP"),
])
def test_a_workbook_without_the_surveys_row_is_a_gap(tmp_path: Path, book: str, sheet: str,
                                                     variable: str) -> None:
    """Regression: a workbook row missing for a survey whose release prints it made the variable
    vanish with no Gap, and the frontier moved past it."""
    write_sample(tmp_path)
    _drop_row(tmp_path, book, sheet)
    run = _rerun(tmp_path)
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        (f"medianLevel.xlsx#{variable}", "workbook_row_missing")]
    assert run.complete_coverage_frontier is None


@pytest.mark.parametrize("edit", [
    lambda text: text.replace(b"2025 Q1 ", b"2O25 Q1 "),            # a year line that misreads
    lambda text: text.replace(b"     Q2             5/13/25", b"     Q1             5/13/25"),
])
def test_a_release_date_list_that_does_not_read_raises(tmp_path: Path, edit: Any) -> None:
    """Regression: a year line that failed to parse gave the next lines the previous year (2025Q2
    a year late); a survey listed twice took the last date."""
    write_sample(tmp_path)
    _replace(tmp_path, "spf-release-dates.txt", edit)
    with pytest.raises(ValueError, match="unreadable line|listed twice"):
        _rerun(tmp_path)


def test_an_errata_list_other_than_the_one_errata_was_written_from_stops_the_run(
        tmp_path: Path) -> None:
    """ERRATA is kept by hand from spf-errata.pdf, whose "Last Updated" heading is typed by hand
    too: a correction added without moving it would be served early. The file read is pinned."""
    write_sample(tmp_path)
    assert load_capture(tmp_path, "spf-errata.pdf").sha256 == spf_adapter.ERRATA_FILE_SHA256
    _replace(tmp_path, "spf-errata.pdf", lambda body: body + b"\n% a page added\n")
    with pytest.raises(ValueError, match="not the file ERRATA was written from"):
        _rerun(tmp_path)


def test_a_correction_that_leaves_the_parents_median_alone_still_stops_its_series(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression (the second review's case): an erratum corrects one TBILL answer; TBILL's median
    stays as printed, the real bill rate built from the same answer moves. Nothing printed
    differs, so the corrected rate opened at the release. Every variable an erratum names now
    takes its implied series with it; an erratum on a series no table prints is refused."""
    write_sample(tmp_path)
    _set_cell(tmp_path, "medianLevel.xlsx", "RR1_TBILL_CPI", "RR1_TBILL_CPI_3", "2.2213")
    corrected = spf_adapter.Erratum(spf_adapter.Survey(2025, 1), date(2025, 5, 16),
                                    frozenset({("RGDP", "2028"), ("TBILL", "2025:Q2")}))
    monkeypatch.setattr(spf_adapter, "ERRATA", (corrected,))
    run = _rerun(tmp_path)
    rates = {code for code in spf_adapter.DERIVED_FROM if code.startswith("RR")}
    assert {(gap.locator, gap.reason) for gap in run.gaps} == {
        (f"medianLevel.xlsx#{code}", "parent_unconfirmed") for code in rates}
    assert ("2025Q1|TBILL|2025:Q2", "printed") in _versions(run)       # its print still holds
    monkeypatch.setattr(spf_adapter, "ERRATA", (spf_adapter.Erratum(
        spf_adapter.Survey(2025, 1), date(2025, 5, 16), frozenset({("RR1_TBILL_CPI", "2025:Q2")})),))
    with pytest.raises(ValueError, match="an erratum names RR1_TBILL_CPI"):
        _rerun(tmp_path)


@pytest.mark.parametrize(("dropped", "variables"), [
    (r"^\s*4\. UNEMPLOYMENT RATE\s+\d", {"UNEMP"}),               # a Table One row
    (r"^\s*\(AVG MONTHLY CHANGE\)", {"EMP"}),                      # a Table Two sub-row
    (r"^\s*MEAN PROBABILITY\s+\d", {"RECESS"}),                    # the decline table's means
    (r"^\s*\(2017=100\)", {"PGDP", "INDPROD", "RGDP", "RCONSUM", "RNRESIN", "RRESINV",
                           "RFEDGOV", "RSLGOV", "RCBI", "REXPORT"}),  # the base-year lines
])
def test_a_printed_row_the_reader_misses_is_a_gap_not_an_unchecked_record(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dropped: str, variables: set[str]) -> None:
    """Fail closed: a release whose row (or base-year line) does not read, as after a layout
    change, gives a Gap for that variable and none of its Records, never Records "not printed"."""
    real = spf_adapter.pdf_lines
    monkeypatch.setattr(spf_adapter, "pdf_lines",
                        lambda body: [line for line in real(body) if not re.match(dropped, line)])
    run = _run(tmp_path)
    # The real bill rates built from an unread parent (PGDP) go with it.
    implied = {code for code, parents in spf_adapter.DERIVED_FROM.items()
               if code.startswith("RR") and parents & variables}
    assert {(gap.locator, gap.reason) for gap in run.gaps} == {
        (f"pdf/spfq125.pdf#{code}", "printed_row_not_read") for code in variables} | {
        (f"medianLevel.xlsx#{code}", "parent_unconfirmed") for code in implied}
    assert not {r.payload["variable"] for r in run.records} & (variables | implied)


def test_a_selection_before_the_checked_releases_is_refused() -> None:
    """Releases before 2017Q1 were never checked against the reader: served, their values would
    go out unchecked."""
    with pytest.raises(ValueError, match="checked from 2017Q1"):
        SpfAdapter(SAMPLE, {"first_survey": "2016Q4", "last_survey": "2017Q1", "pdfs": {}})


def test_a_changed_workbook_header_raises_instead_of_becoming_a_gap(tmp_path: Path) -> None:
    """Regression: a layout change was caught with the missing-file errors and became a quiet
    ``capture_unavailable`` Gap."""
    write_sample(tmp_path)
    _replace(tmp_path, "medianLevel.xlsx", lambda body: _edit_member(
        body, "xl/sharedStrings.xml", lambda xml: xml.replace("<t>RGDP2</t>", "<t>RGDP_Q2</t>")))
    with pytest.raises(ValueError, match="unrecognised column 'RGDP_Q2'"):
        _rerun(tmp_path)


@pytest.mark.parametrize("first", ["2025Q1", "2025Q2"])
def test_a_survey_the_release_date_list_does_not_name_is_a_gap(tmp_path: Path, first: str) -> None:
    """Regression: a survey missing from the captured list raised ValueError (its Gap named a
    period the window did not declare; with no dated survey the window had no periods)."""
    write_sample(tmp_path)
    _replace(tmp_path, "spf-release-dates.txt",
             lambda body: body.split(b"     Q2             5/13/25")[0])
    run = SpfAdapter(tmp_path, {"first_survey": first, "last_survey": "2025Q2",
                                "pdfs": {"2025Q1": "pdf/spfq125.pdf"}}).run(run_id="t")
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("spf-release-dates.txt", "release_date_unknown:2025Q2")]
    assert run.complete_coverage_frontier is None            # no period: held before all
    assert bool(run.records) == (first == "2025Q1")


def test_a_missing_release_pdf_or_probability_file_is_a_gap(tmp_path: Path) -> None:
    write_sample(tmp_path)
    (tmp_path / "pdf" / "spfq125.pdf").unlink()
    (tmp_path / "Mean_PRGDP_Level.xlsx").unlink()
    run = _rerun(tmp_path)
    assert not run.records
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("Mean_PRGDP_Level.xlsx", "capture_unavailable"), ("pdf/spfq125.pdf", "pdf_unavailable")]


# ---------------------------------------------------------------- 2025Q4, after the shutdown

def test_2025q4_jump_off_quarter_is_a_forecast_except_rates_and_cpi(tmp_path: Path) -> None:
    """Regression: 2025Q4's releases print no ACTUAL over 2025:Q3 (the shutdown left it without
    data, and the panel projected it), yet its column was served as printed actuals. The
    release's note keeps the interest rates and the CPI rates as actuals."""
    write_sample(tmp_path)
    record_capture(tmp_path, "pdf/spfq425.pdf", "https://www.philadelphiafed.org/-/media/frbp/assets/"
                   "surveys-and-data/survey-of-professional-forecasters/2025/spfq425.pdf",
                   Q4_2025_PAGES.read_bytes(), captured_at=datetime(2026, 11, 13, tzinfo=UTC))
    run = SpfAdapter(tmp_path, {"first_survey": "2025Q4", "last_survey": "2025Q4",
                                "pdfs": {"2025Q4": "pdf/spfq425.pdf"}}).run(run_id="t")
    assert run.gaps == ()
    records = _versions(run)
    rgdp = records[("2025Q4|RGDP|2025:Q3", "printed")]
    assert (rgdp["kind"], rgdp["value"]) == ("forecast", 23930.0559)     # RGDP1; printed 23930
    assert rgdp["flag"] is None
    for code, value in (("TBILL", 4.1), ("TBOND", 4.26), ("CPI", 3.1), ("CORECPI", 3.3)):
        actual = records[(f"2025Q4|{code}|2025:Q3", "printed")]
        assert (actual["kind"], actual["value"]) == ("actual_as_printed", value)
    assert records[("2025Q4|PCE|2025:Q3", "printed")]["kind"] == "forecast"
    assert ("2025Q4|BOND|2025:Q3", "printed") not in records             # an actual printed N.A.
    assert records[("2025Q4|SPR_TBOND_TBILL|2025:Q3", "printed")]["kind"] == "actual_as_printed"


def test_only_a_whole_pdf_counts_as_a_copy() -> None:
    """The Archive's first copies of spfq319 and spfq420 are cut at 1 MiB."""
    body = (SAMPLE / "pdf" / "spfq125.pdf").read_bytes()
    assert whole_pdf(body)
    assert not whole_pdf(body[:len(body) // 2])


@pytest.mark.parametrize("pdf", [SAMPLE / "pdf" / "spfq125.pdf", Q4_2025_PAGES])
def test_no_committed_release_pdf_holds_the_page_that_names_the_forecasters(pdf: Path) -> None:
    """Each release thanks its forecasters by name and employer (page 8 of spfq125.pdf). The
    committed copies are cut to the table pages, which name no one."""
    text = " ".join(pdf_lines(pdf.read_bytes()))
    assert "TABLE ONE" in text
    assert "thanks the following" not in text and "forecasters for their" not in text


# ---------------------------------------------------------------- which PDF is the first print

SPF_2024 = ("https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/"
            "survey-of-professional-forecasters/2024/spfq124.pdf")
# 2024Q1, released 2024-02-09. Its live PDF (digest LIVE_2024) says it was saved 2024-02-12 13:32
# UTC. The Archive listing of the frbp/assets 2024 folder (2026-11-14) holds the release-day copy
# with other content, then today's file; the research-and-data folder's listing is empty ([]).
LIVE_2024 = "BZBFQLSSBBTY22FHHRCTH6645JC2S2UG"
ROWS_2024 = {"20240209151641": "SQMQLNS3BQ63KCFVL2TH72TPSHRQNYWD",
             "20240509231052": LIVE_2024, "20240929033658": LIVE_2024}
RELEASE_END_2024 = datetime(2024, 2, 10, 4, 59, 59, 999999, tzinfo=UTC)     # end of 2024-02-09, EST


def _at_utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.mark.parametrize(("live_saved", "rows", "whole", "chosen"), [
    # The real listings: the release-day copy is the first print.
    ("2024-02-12T13:32:18", list(ROWS_2024), set(ROWS_2024), "20240209151641"),
    # Only the empty folder's listing: nothing shows this file was the print (it was not).
    ("2024-02-12T13:32:18", [], set(), None),
    # The release-day copy cannot be fetched whole: no first print, never today's file instead.
    ("2024-02-12T13:32:18", list(ROWS_2024), {"20240509231052"}, None),
    # 2026Q3's case: saved after the release, the Archive's only capture is this very file.
    ("2024-02-12T13:32:18", ["20240509231052"], {"20240509231052"}, "live"),
    # An undated live PDF proves nothing; the release-day copy (dated in time) does.
    (None, list(ROWS_2024), set(ROWS_2024), "20240209151641"),
    # Saved by the end of the release day: the live PDF, without reading any listing.
    ("2024-02-09T18:00:00", None, set(), "live"),
])
def test_the_first_print_is_proven_by_the_pdfs_dates_or_the_archives_copy_of_it(
        live_saved: str | None, rows: list[str] | None, whole: set[str], chosen: str | None) -> None:
    """Regression: an empty listing (normal for one of the two folders) let the 2024Q1 re-save
    stand as the first print, and an early copy that could not be fetched fell through to a later
    one. Only the Archive fetch is stood in for; a copy's save time is its capture day here."""
    def listing() -> list[CdxRow]:
        assert rows is not None, "a PDF saved by its release day needs no listing"
        return [CdxRow(stamp, SPF_2024, ROWS_2024[stamp], "200", "2400000") for stamp in rows]

    live = live_saved and _at_utc(live_saved)
    dates = {"live": PdfDates(live, live)} | {
        stamp: PdfDates(day, day) for stamp in rows or ()
        for day in [_at_utc(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}")]}
    digest = {"live": LIVE_2024} | ROWS_2024
    result = choose_print("live", RELEASE_END_2024, listing,
                          lambda row: row.timestamp if row.timestamp in whole else None,
                          dates.__getitem__, digest.__getitem__)
    assert result == chosen


# 2017Q1, released 2017-02-10. The live spfq117.pdf is the May 2022 re-save: created 2017-02-09,
# modified 2022-05-16, digest RESAVE_2017. Rows of the real frbp/assets 2017 listing (2026-11-14):
# the old file seen again (revisits of ORIGINAL_2017), a refusal, then the re-save; every 200
# capture of the old file sits in the other folder's listing.
RESAVE_2017 = "RREEC7NV547JYKYZNUS5IE7LRZWCWOVF"
ORIGINAL_2017 = "LFZOLJTDVITQFV3WRJWY6KJOHKAOLHO4"
LIVE_DATES_2017 = PdfDates(_at_utc("2017-02-09T20:41:07"), _at_utc("2022-05-16T20:21:09"))
FRBP_2017 = [("20210821042310", ORIGINAL_2017, "-"), ("20220101153941", "PFDKM54AHLVUDLPYEKKNUFDQ5WJN56UQ", "403"),
             ("20220423044918", ORIGINAL_2017, "-"), ("20220906201918", RESAVE_2017, "200"),
             ("20230521130640", RESAVE_2017, "200"), ("20250703234914", RESAVE_2017, "200")]
SPF_2017 = SPF_2024.replace("2024/spfq124", "2017/spfq117")


@pytest.mark.parametrize("rows", [FRBP_2017, [row for row in FRBP_2017 if row[1] == RESAVE_2017]])
def test_a_pdf_created_by_its_release_and_modified_after_is_never_the_first_print(
        rows: list[tuple[str, str, str]]) -> None:
    """Regression (third review, T1): with the old folder's 2017 listing come back empty, the
    other folder's listing holds the re-save and no 200 capture of other content before its save,
    so the live 2017Q1 re-save stood as the first print and no Archive copy was tried. Its own
    dates already say it is a later save of a file made by the release: unproven whatever the
    listings show."""
    cdx = [CdxRow(stamp, SPF_2017, digest, status, "1") for stamp, digest, status in rows]
    release_end = datetime(2017, 2, 11, 4, 59, 59, 999999, tzinfo=UTC)      # end of 2017-02-10, EST
    assert not spf_adapter.proven_print(LIVE_DATES_2017, release_end, RESAVE_2017, cdx)
    chosen = choose_print("live", release_end, lambda: cdx, lambda row: None,
                          {"live": LIVE_DATES_2017}.__getitem__, {"live": RESAVE_2017}.__getitem__)
    assert chosen is None                   # no 200 capture to try before the save: a Gap


def test_other_content_before_this_files_first_capture_shows_an_earlier_print() -> None:
    """Regression (third review, T3): the real 2024Q1 rows with the release-day copy moved to
    2024-02-13, after the re-save's ModDate (2024-02-12) but months before the re-save's own first
    capture (2024-05-09). That copy is still an earlier print; it was not counted."""
    moved = {"20240213120000": ROWS_2024["20240209151641"]} | {
        stamp: digest for stamp, digest in ROWS_2024.items() if digest == LIVE_2024}
    cdx = [CdxRow(stamp, SPF_2024, digest, "200", "1") for stamp, digest in moved.items()]
    live = PdfDates(_at_utc("2024-02-10T17:39:19"), _at_utc("2024-02-12T13:32:18"))
    assert not spf_adapter.proven_print(live, RELEASE_END_2024, LIVE_2024, cdx)
    assert spf_adapter.proven_print(live, RELEASE_END_2024, LIVE_2024, cdx[1:])   # without it


def _listing(raw_root: Path, name: str, first: str, last: str, rows: list[tuple[str, str]]) -> str:
    """A saved CDX listing of the 2025 folder, requested for ``first``..``last``: the rows
    (timestamp, digest) of spfq125.pdf."""
    url = str(httpx.URL("https://web.archive.org/cdx/search/cdx", params={
        "url": "https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/"
               "survey-of-professional-forecasters/2025/spfq", "output": "json", "from": first,
        "to": last, "matchType": "prefix", "fl": "timestamp,original,digest,statuscode,length"}))
    body = [["timestamp", "original", "digest", "statuscode", "length"]] + [
        [stamp, SPF_2024.replace("2024/spfq124", "2025/spfq125"), digest, "200", "1"]
        for stamp, digest in rows]
    record_capture(raw_root, f"wayback/{name}.json", url, json.dumps(body).encode() if rows else b"[]",
                   captured_at=datetime(2026, 11, 14, tzinfo=UTC))
    return f"wayback/{name}.json"


@pytest.mark.parametrize(("listings", "proven"), [
    ([("20250101", "20261114", [("20250301000000", "OWN")])], True),
    ([("20250101", "20261114", [("20250301000000", "OWN")]), ("20250101", "20261114", [])], True),
    ([("20250101", "20261114", [])], False),                                    # holds nothing
    ([("20250101", "20250212", [])], False),                                    # ends before the save
    ([("20250213", "20261114", [("20250301000000", "OWN")])], False),           # starts after the release
    ([("20250101", "20261114", [("20250212160000", "OTHER"), ("20250301000000", "OWN")])], False),
    ([], False),                                                                # none named
    (None, False),                                                              # named, not stored
])
def test_a_pdf_saved_after_its_release_stands_only_on_a_listing_that_shows_it(
        tmp_path: Path, listings: list[tuple[str, str, list[tuple[str, str]]]] | None,
        proven: bool) -> None:
    """The Adapter checks the named PDF again. 2025Q1's says it was saved 2025-02-13 18:41 UTC;
    with the release moved to 2025-02-12 it is a later save. It stands only on listings that cover
    the release day through the save, hold this very file, and hold no other content before the
    save. Regression: an empty listing, or one that ended before the release, let it stand."""
    write_sample(tmp_path)
    _replace(tmp_path, "spf-release-dates.txt",
             lambda text: text.replace(b"2/11/25             2/14/25", b"2/11/25             2/12/25"))
    own = spf_adapter.pdf_digest((tmp_path / "pdf" / "spfq125.pdf").read_bytes())
    names = ["wayback/absent.json"] if listings is None else [
        _listing(tmp_path, f"cdx-{n}", first, last,
                 [(stamp, own if digest == "OWN" else digest) for stamp, digest in rows])
        for n, (first, last, rows) in enumerate(listings)]
    selection = json.loads((tmp_path / "selection.json").read_text())
    run = SpfAdapter(tmp_path, selection | {"listings": {"2025": names}}).run(run_id="t")
    assert [(g.locator, g.reason) for g in run.gaps] == (
        [] if proven else [("pdf/spfq125.pdf", "first_print_unproven")])


def _with_dates(body: bytes, **dates: str) -> bytes:
    """The PDF's pages with other Info dates (``ModDate``, ``CreationDate``), as another save."""
    reader = pypdf.PdfReader(io.BytesIO(body))
    writer = pypdf.PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.add_metadata({f"/{key}": value for key, value in dates.items()})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.mark.parametrize("dates", [
    {},                                                         # undated: proves nothing
    # Created by the release, modified a year later (a re-save): its own dates say so.
    {"CreationDate": "D:20250213133935-05'00'", "ModDate": "D:20260516090000-04'00'"},
    {"ModDate": "D:20250214230000"},                            # no zone: as late as UTC-12
    {"ModDate": "D:20250213134145-05'00'", "CreationDate": "D:20250216090000-05'00'"},
])
def test_a_pdf_whose_dates_do_not_show_it_saved_by_the_release_proves_nothing(
        tmp_path: Path, dates: dict[str, str]) -> None:
    """Regression: an undated PDF counted as proven; a date without a zone was read as UTC (up to
    five hours early in New York; 23:00 on 2025-02-14 there is after the release day); a
    CreationDate later than the ModDate was ignored. With no listing, each is a Gap."""
    write_sample(tmp_path)
    _replace(tmp_path, "pdf/spfq125.pdf", lambda body: _with_dates(body, **dates))
    assert [(g.locator, g.reason) for g in _rerun(tmp_path).gaps] == [
        ("pdf/spfq125.pdf", "first_print_unproven")]


def test_a_re_save_named_with_a_listing_that_holds_only_it_is_still_refused(tmp_path: Path) -> None:
    """Regression (T1, at the Adapter): 2025Q1's pages re-saved a year after their release, named
    with a listing that covers the release through the save and holds only this file. Its own
    CreationDate (by the release) and ModDate (after) say it is a later save: a Gap."""
    write_sample(tmp_path)
    _replace(tmp_path, "pdf/spfq125.pdf", lambda body: _with_dates(
        body, CreationDate="D:20250213133935-05'00'", ModDate="D:20260516090000-04'00'"))
    own = spf_adapter.pdf_digest((tmp_path / "pdf" / "spfq125.pdf").read_bytes())
    name = _listing(tmp_path, "cdx-2025", "20250101", "20261114", [("20260601000000", own)])
    selection = json.loads((tmp_path / "selection.json").read_text())
    run = SpfAdapter(tmp_path, selection | {"listings": {"2025": [name]}}).run(run_id="t")
    assert [(g.locator, g.reason) for g in run.gaps] == [("pdf/spfq125.pdf", "first_print_unproven")]
