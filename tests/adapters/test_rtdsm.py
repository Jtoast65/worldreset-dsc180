"""Philadelphia Fed Real-Time Data Set (RTDSM): Records, Available-at and Gaps from small
synthetic Raw captures."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from worldreset.adapters.capture import record_capture, write_selection
from worldreset.adapters.rtdsm.adapter import RtdsmAdapter, vintage_month
from worldreset.core.models import Record

CAPTURED = datetime(2026, 11, 11, 1, 0, tzinfo=UTC)
BASE = "https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/real-time-data/data-files/xlsx/"
NA = "#N/A"
MONTHS = [f"2024:{m:02d}" for m in range(9, 13)] + [f"2025:{m:02d}" for m in range(1, 13)]


def _book(header: list[str], rows: list[list[Any]], sheet: str = "data") -> bytes:
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = sheet
    ws.append(header)
    for row in rows:
        ws.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _pcpi() -> bytes:
    """PCPI25M10 prints 2024:09..2025:09; 25M11 prints the same (October 2025 was never
    collected); 25M12 revises 2025:08, leaves October empty (#N/A) and prints November."""
    level = {m: 310.0 + i for i, m in enumerate(MONTHS)}
    rows = []
    for m in MONTHS:
        printed = level[m] if m <= "2025:09" else NA
        revised = 330.0 if m == "2025:08" else printed
        dec = level[m] if m == "2025:11" else (NA if m >= "2025:10" else revised)
        rows.append([m, printed, printed, dec])
    return _book(["DATE", "PCPI25M10", "PCPI25M11", "PCPI25M12"], rows, "pcpi")


def _routput() -> bytes:
    quarters = ["2024:Q4", "2025:Q1", "2025:Q2", "2025:Q3"]
    rows = [["2024:Q4", 100.0, 100.0], ["2025:Q1", 101.0, 101.0], ["2025:Q2", NA, 102.0],
            ["2025:Q3", NA, NA]]
    assert [r[0] for r in rows] == quarters
    return _book(["DATE", "ROUTPUT25M11", "ROUTPUT25M12"], rows, "routput")


def write_sample(raw_root: Path) -> dict[str, Any]:
    record_capture(raw_root, "pcpiMvMd.xlsx", BASE + "pcpiMvMd.xlsx", _pcpi(),
                   captured_at=CAPTURED)
    record_capture(raw_root, "routputMvQd.xlsx", BASE + "routputMvQd.xlsx", _routput(),
                   captured_at=CAPTURED)
    # PCPIX names a workbook that was never captured: a Gap.
    selection = {"variables": ["PCPI", "ROUTPUT", "PCPIX"], "first_vintage": "2025-10",
                 "last_vintage": "2025-12", "first_observation": "2025:01"}
    write_selection(raw_root, selection)
    return selection


def _by_id(run: Any) -> dict[str, Record]:
    return {record.record_id: record for record in run.records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = RtdsmAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_id(run)
    # The first selected vintage prints every kept observation; its newest month is 2025:09,
    # whose CPI was released 2025-10-24 08:30 New York (EDT).
    first = records["rtdsm:PCPI:2025:08:PCPI25M10"]
    assert first.available_at == datetime(2025, 10, 24, 12, 30, tzinfo=UTC)
    assert first.payload["value"] == 321.0 and first.payload["flag"] is None
    # The revision: a later vintage that prints a new value is a new version, opening at the
    # release of its own newest month, 2025-12-18 08:30 New York (EST, so 13:30 UTC).
    revised = records["rtdsm:PCPI:2025:08:PCPI25M12"]
    assert revised.available_at == datetime(2025, 12, 18, 13, 30, tzinfo=UTC)
    assert revised.logical_key == first.logical_key == "PCPI:2025:08"
    assert revised.payload["value"] == 330.0 and revised.payload["flag"] == "revision"
    assert revised.native_order > first.native_order
    # The change is computed inside each vintage: 2025:09 changes in 25M12 because its prior
    # month was revised, though its own level did not.
    assert records["rtdsm:PCPI:2025:09:PCPI25M10"].payload["change"] == round(
        (322.0 / 321.0 - 1) * 100, 4)
    assert records["rtdsm:PCPI:2025:09:PCPI25M12"].payload["change"] == round(
        (322.0 / 330.0 - 1) * 100, 4)
    # PCPI25M11 adds no month and changes nothing, so it gives no Record.
    assert not [r for r in records if r.endswith("PCPI25M11")]
    # The interior #N/A of 2025:10 is a not_published Record from the first vintage that shows
    # the hole; November's change is None (its prior month is missing).
    hole = records["rtdsm:PCPI:2025:10:PCPI25M12"]
    assert hole.payload["kind"] == "missing" and hole.payload["flag"] == "not_published"
    assert hole.available_at == datetime(2025, 12, 18, 13, 30, tzinfo=UTC)
    assert records["rtdsm:PCPI:2025:11:PCPI25M12"].payload["change"] is None
    assert run.extras["not_published"] == ["rtdsm:PCPI:2025:10:PCPI25M12"]
    # Trailing #N/A (not yet released) is no Record: 2025:12 never appears.
    assert not [r for r in records if ":2025:12:" in r]
    # GDP: the end of the 15th of the vintage month in New York, the next UTC day; q/q
    # growth at an annual rate inside the vintage.
    q2 = records["rtdsm:ROUTPUT:2025:Q2:ROUTPUT25M12"]
    assert q2.available_at == datetime(2025, 12, 16, 4, 59, 59, 999999, tzinfo=UTC)
    assert q2.payload["change"] == round(((102.0 / 101.0) ** 4 - 1) * 100, 4)
    assert "rtdsm:ROUTPUT:2025:Q1:ROUTPUT25M11" in records
    # The workbook that was never captured is a Gap.
    assert [(g.locator, g.reason.split(":")[0]) for g in run.gaps] == \
        [("pcpixMvMd.xlsx", "capture_unavailable")]


def test_vintage_years_expand_and_unknown_labels_fail_closed() -> None:
    assert vintage_month("PCPI98M11", "PCPI") == "1998-11"
    assert vintage_month("PCPI25M2", "PCPI") == "2025-02"
    assert vintage_month("RUC26Q1", "RUC") == "2026-02"
    assert vintage_month("ROUTPUT65M11", "ROUTPUT") == "1965-11"
    with pytest.raises(ValueError):
        vintage_month("PCPIX25M12", "PCPI")


def test_vintages_sort_by_expanded_year_not_label(tmp_path: Path) -> None:
    # Columns out of order (25 before 99 as text): the 1999 vintage must come first.
    body = _book(["DATE", "NOUTPUT25M11", "NOUTPUT99M11"],
                 [["1999:Q3", 9000.0, 9200.0], ["2025:Q3", 30000.0, NA]])
    record_capture(tmp_path, "noutputMvQd.xlsx", BASE + "noutputMvQd.xlsx", body,
                   captured_at=CAPTURED)
    selection = {"variables": ["NOUTPUT"], "first_vintage": "1999-01", "last_vintage": "2025-12"}
    run = RtdsmAdapter(tmp_path, selection).run(run_id="sort")
    assert run.extras["vintages"]["NOUTPUT"] == ["NOUTPUT99M11", "NOUTPUT25M11"]
    records = _by_id(run)
    assert records["rtdsm:NOUTPUT:1999:Q3:NOUTPUT25M11"].payload["flag"] == "revision"


def sample_records(tmp_path: Path) -> list[Record]:
    return list(RtdsmAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
