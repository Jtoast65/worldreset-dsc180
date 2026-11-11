"""Philadelphia Fed SPF: Records, Available-at, the erratum's two versions and Gaps from synthetic
Raw captures (small workbooks and a release PDF with a text layer)."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.spf import adapter as spf
from worldreset.adapters.spf.adapter import SpfAdapter, printed_tables
from worldreset.core.models import Record

CAPTURED = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
BASE = "https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/survey-of-professional-forecasters"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

RELEASE_DATES = (
    "Survey     Deadline   News Release Date\n"
    "2024  Q4   11/12/24   11/15/24\n"
    "2025  Q1    2/11/25    2/14/25\n"
)
# The release PDF's two tables, found by title: levels (with the actuals) and growth rates.
PDF_LINES = [
    "TABLE ONE",
    "MAJOR MACROECONOMIC INDICATORS, MEDIANS OF FORECASTER PREDICTIONS",
    "",
    "                         2024     2025     2025     2024     2025     2028",
    "          FORECASTERS    Q4       Q1       Q2       ANNUAL   ANNUAL   ANNUAL",
    " 4. UNEMPLOYMENT RATE      35    4.1      4.1      N.A.     4.0      4.2      4.3",
    " 8. 3-MONTH TREASURY BILL  35    4.4      4.5      4.3      5.1      4.2      3.4",
    "12. REAL GDP               35    23500.0  23620.4  23741.3  23300.0  23800.1  25291.0",
    "TABLE TWO",
    "MAJOR MACROECONOMIC INDICATORS, PERCENTAGE CHANGES AT ANNUAL RATES",
    "",
    "                         2024     2025     2025     2024     2025     2028",
    "          FORECASTERS    Q4       Q1       Q2       ANNUAL   ANNUAL   ANNUAL",
    "12. REAL GDP               35    2.4      2.1      1.9      2.8      2.0      1.8",
]


def make_pdf(lines: list[str]) -> bytes:
    """A one-page PDF whose text layer holds ``lines`` in a fixed-width font."""
    def esc(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = "\n".join(["BT /F1 8 Tf 10 TL 20 780 Td"] + [f"({esc(t)}) Tj T*" for t in lines]
                       + ["ET"]).encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
                b"/Resources << /Font << /F1 5 0 R >> >> >>"),
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def make_book(sheets: dict[str, tuple[list[str], list[list[Any]]]]) -> bytes:
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, (header, rows) in sheets.items():
        sheet = book.create_sheet(name)
        sheet.append(["YEAR", "QUARTER", *header])
        for row in rows:
            sheet.append(row)
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


LEVELS = {
    # <VAR>1 is the panel's view of 2024:Q4, never served; 2 = 2025:Q1, 3 = 2025:Q2, A = 2025,
    # D = 2028. The erratum of 2025-05-16 moved RGDPD's median from the printed 25291 to 25297.09.
    "RGDP": (["RGDP1", "RGDP2", "RGDP3", "RGDPA", "RGDPD"],
             [[2025, 1, 23490.0, 23620.41, 23741.26, 23800.12, 25297.09]]),
    "UNEMP": (["UNEMP1", "UNEMP2", "UNEMP3", "UNEMPA", "UNEMPD"], [[2025, 1, 4.1, 4.1, "#N/A", 4.2, 4.3]]),
    "TBILL": (["TBILL1", "TBILL2", "TBILL3", "TBILLA", "TBILLD"], [[2025, 1, 4.4, 4.5, 4.0, 4.2, 3.4]]),
}
GROWTH = {"RGDP": (["dRGDP2", "dRGDP3", "dRGDPA", "dRGDPD"], [[2025, 1, 2.1, 1.9, 2.0, 1.8]])}
# Three bins per year for 2025..2028 (a synthetic era; the real labels come from BIN_ERAS).
PRGDP = ([f"PRGDP{n}" for n in range(1, 13)],
         [[2025, 1, 10.0, 60.0, 30.0, 8.0, 62.0, 30.0, 7.0, 63.0, 30.0, 5.0, 70.0, 25.0]])


def _save(raw_root: Path, name: str, url: str, body: bytes, content_type: str) -> None:
    record_capture(raw_root, name, url, body, captured_at=CAPTURED, content_type=content_type)


def write_captures(raw_root: Path, *, pdf: bool = True, probabilities: bool = False) -> None:
    _save(raw_root, "spf-release-dates.txt", f"{BASE}/spf-release-dates.txt",
          RELEASE_DATES.encode(), "text/plain")
    _save(raw_root, "medianLevel.xlsx", f"{BASE}/historical-data/medianlevel.xlsx",
          make_book(LEVELS), XLSX)
    _save(raw_root, "medianGrowth.xlsx", f"{BASE}/historical-data/mediangrowth.xlsx",
          make_book(GROWTH), XLSX)
    if pdf:
        _save(raw_root, "pdf/spfq125.pdf", f"{BASE}/2025/spfq125.pdf", make_pdf(PDF_LINES),
              "application/pdf")
    if probabilities:
        _save(raw_root, "Mean_PRGDP_Level.xlsx", f"{BASE}/historical-data/mean_prgdp_level.xlsx",
              make_book({"PRGDP": PRGDP}), XLSX)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Survey 2025Q1: the erratum of 2025-05-16, a missing cell, a printed actual and a mismatch."""
    write_captures(raw_root)
    return {"first_survey": "2025Q1", "last_survey": "2025Q1"}


def _versions(records: tuple[Record, ...]) -> dict[tuple[str, str], Record]:
    return {(record.logical_key, record.vintage_key): record for record in records}


def test_the_pdf_tables_are_found_by_title_and_read_by_their_own_header() -> None:
    printed = printed_tables(PDF_LINES)
    assert printed[("level", "RGDP", "2028")] == "25291.0"
    assert printed[("actual_level", "RGDP", "2024:Q4")] == "23500.0"
    assert printed[("actual_level", "RGDP", "2024")] == "23300.0"
    assert printed[("growth", "RGDP", "2025")] == "2.0"
    assert printed[("level", "UNEMP", "2025:Q2")] == "N.A."


def test_the_erratum_gives_the_printed_value_then_the_workbook_value(tmp_path: Path) -> None:
    run = SpfAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _versions(run.records)
    first = records[("2025Q1|RGDP|2028", "printed")]
    later = records[("2025Q1|RGDP|2028", "2025-05-16")]
    # End of the release day, 2025-02-14 in New York (EST), and of the erratum's day (EDT).
    assert first.available_at == datetime(2025, 2, 15, 4, 59, 59, 999999, tzinfo=UTC)
    assert later.available_at == datetime(2025, 5, 17, 3, 59, 59, 999999, tzinfo=UTC)
    assert (first.payload["value"], later.payload["value"]) == (25291.0, 25297.09)
    assert (first.native_order, later.native_order) == (0, 1)
    assert first.payload["growth"] == later.payload["growth"] == 1.8
    assert first.payload["label"] == "Real GDP"
    assert later.payload["growth_label"] == "Real GDP, % change, annual rate"
    # A cell that matches its print, in the same survey, has no second version.
    assert ("2025Q1|RGDP|2025:Q2", "2025-05-16") not in records
    assert records[("2025Q1|RGDP|2025:Q2", "printed")].payload["value"] == 23741.26


def test_actuals_come_from_the_print_and_missing_cells_stay_missing(tmp_path: Path) -> None:
    run = SpfAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _versions(run.records)
    actual = records[("2025Q1|RGDP|2024:Q4", "printed")].payload
    assert (actual["value"], actual["growth"], actual["kind"]) == (23500.0, 2.4, "actual_as_printed")
    missing = records[("2025Q1|UNEMP|2025:Q2", "printed")].payload
    assert (missing["value"], missing["kind"], missing["flag"]) == (None, "missing", "not_published")


def test_a_workbook_value_that_differs_from_its_print_fails_closed(tmp_path: Path) -> None:
    run = SpfAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("medianLevel.xlsx#TBILL3", "workbook_differs_from_print")]
    # The erratum names RGDP and PRGDP only: TBILL's mismatch is never explained by it.
    assert not any(key == "2025Q1|TBILL|2025:Q2" for key, _ in _versions(run.records))


def test_a_survey_without_its_release_pdf_is_a_gap(tmp_path: Path) -> None:
    write_captures(tmp_path, pdf=False)
    run = SpfAdapter(tmp_path, {"first_survey": "2025Q1", "last_survey": "2025Q1"}).run(run_id="t")
    assert not run.records
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("pdf/spfq125.pdf", "pdf_unavailable:FileNotFoundError")]


def test_annual_rows_carry_mean_probability_bins_in_the_eras_labels(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_captures(tmp_path, probabilities=True)
    selection = {"first_survey": "2025Q1", "last_survey": "2025Q1", "probabilities": ["PRGDP"]}
    run = SpfAdapter(tmp_path, selection).run(run_id="t")
    assert ("Mean_PRGDP_Level.xlsx#PRGDP", "bin_labels_unknown") in {
        (gap.locator, gap.reason) for gap in run.gaps}            # no era listed: never guessed
    monkeypatch.setitem(spf.BIN_ERAS, "PRGDP",
                        [("2020Q2", "2026Q4", ("3.0 or more", "0.0 to 2.9", "below 0.0"), 4)])
    run = SpfAdapter(tmp_path, selection).run(run_id="t")
    records = _versions(run.records)
    # The erratum moved real GDP's probabilities: the first print is not read, the later is.
    assert records[("2025Q1|RGDP|2025", "printed")].payload["probabilities"] == [
        ["3.0 or more", 10.0], ["0.0 to 2.9", 60.0], ["below 0.0", 30.0]]
    assert records[("2025Q1|RGDP|2028", "printed")].payload["probabilities"] is None
    assert records[("2025Q1|RGDP|2028", "2025-05-16")].payload["probabilities"] == [
        ["3.0 or more", 5.0], ["0.0 to 2.9", 70.0], ["below 0.0", 25.0]]
    assert records[("2025Q1|RGDP|2025:Q1", "printed")].payload["probabilities"] is None


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: forecasts, an actual, a missing cell, an erratum."""
    return list(SpfAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
