"""EIA Short-Term Energy Outlook: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_steo.adapter import EiaSteoAdapter
from worldreset.core.models import Record

CAPTURED = datetime(2026, 10, 28, tzinfo=UTC)
OUTLOOK = """<table>
<tr><td>January 2025</td><td>1/14/2025</td><td><a class="ico_pdf" href="archives/jan25.pdf">jan25.pdf</a></td>
<td><a href="archives/jan25_base.xlsx">x</a></td><td><a href="archives/notice_data_01_15_2025.php">Notice</a></td></tr>
<tr><td>December 2024</td><td>12/10/2024</td><td><a class="ico_pdf" href="archives/dec24.pdf">dec24.pdf</a></td>
<td><a href="archives/dec24_base.xlsx">x</a></td><td></td></tr>
<tr><td>November 2024</td><td>11/13/2024</td><td><a class="ico_pdf" href="archives/nov24.pdf">nov24.pdf</a></td>
<td><a href="archives/nov24_base.xlsx">x</a></td><td></td></tr>
</table>"""


def _workbook(last_history: int, wti: list[float], broken: bool = False) -> bytes:
    """A STEO workbook: the Dates sheet and table 2 with two years of monthly columns."""
    book = openpyxl.Workbook()
    dates = book.active
    dates.title = "Dates"
    dates.append(["Last Historical Month--- ", None, None, last_history])
    sheet = book.create_sheet("2tab")
    sheet.append(["Table of Contents", "Table 2.  Energy Prices"])
    sheet.append([None, "U.S. Energy Information Administration | Short-Term Energy Outlook"])
    sheet.append(["Forecast date:", None, 2024, *[None] * 11, 2025, *[None] * 11])
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    sheet.append(["Thursday, January 9, 2025", None, *(["Quarter"] if broken else months), *months])
    sheet.append([None, "Crude Oil (dollars per barrel)"])
    sheet.append(["WTIPUUS", "West Texas Intermediate Spot Average", *wti])
    sheet.append(["WTIPUUS", "West Texas Intermediate Spot Average (repeated)", *wti])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _capture(raw_root: Path, filename: str, url: str, body: bytes) -> None:
    record_capture(raw_root, filename, url, body, captured_at=CAPTURED)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """December 2024 (history to November) and January 2025 (history to December, reposted after
    its correction notice), which revises the November value and turns December into history."""
    _capture(raw_root, "steo-outlook.html", "https://www.eia.gov/outlooks/steo/outlook.php", OUTLOOK.encode())
    december = [70.0 + n for n in range(22)] + [71.0, 71.5]
    january = [70.0 + n for n in range(22)] + [72.5, 73.0]
    january[10] = 80.25                    # the November 2024 value, revised
    _capture(raw_root, "dec24_base.xlsx", "https://www.eia.gov/outlooks/steo/archives/dec24_base.xlsx",
             _workbook(202411, december))
    _capture(raw_root, "jan25_base.xlsx", "https://www.eia.gov/outlooks/steo/archives/jan25_base.xlsx",
             _workbook(202412, january))
    return {"issues": ["dec24", "jan25"], "outlook": "steo-outlook.html"}


def _by_id(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.record_id: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = EiaSteoAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_id(run.records)
    first = records["eia-steo:2tab:WTIPUUS:2024-11:2024-12"]
    revised = records["eia-steo:2tab:WTIPUUS:2024-11:2025-01"]
    # A regular issue: its release day at 12:15 New York.
    assert first.available_at == datetime(2024, 12, 10, 17, 15, tzinfo=UTC)
    assert first.payload == {"table": "2tab", "table_title": "Table 2. Energy Prices", "series": "WTIPUUS",
                             "name": "West Texas Intermediate Spot Average", "month": "2024-11",
                             "issue_month": "2024-12", "value": "80", "unit": "dollars per barrel",
                             "kind": "value", "flag": None}
    # A reposted issue: the end of its correction notice's day; the original is a Gap.
    assert revised.available_at == datetime(2025, 1, 16, 4, 59, 59, 999999, tzinfo=UTC)
    assert (revised.payload["value"], revised.payload["flag"]) == ("80.25", "repost_after_correction_notice")
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("jan25_base.xlsx", "original_before_repost_not_captured")]
    # December 2024 is a forecast in the December issue and history in January's.
    assert records["eia-steo:2tab:WTIPUUS:2024-12:2024-12"].payload["kind"] == "forecast"
    assert records["eia-steo:2tab:WTIPUUS:2024-12:2025-01"].payload["kind"] == "value"
    assert first.logical_key == revised.logical_key and first.native_order < revised.native_order
    # A code printed twice in one table keeps both rows.
    assert "eia-steo:2tab:WTIPUUS#2:2024-11:2024-12" in records
    # Every printed month of both rows is a Record.
    assert len([r for r in run.records if r.vintage_key == "2024-12"]) == 2 * 24


def test_an_unrecognised_layout_and_an_unlisted_issue_are_gaps(tmp_path: Path) -> None:
    write_sample(tmp_path)
    _capture(tmp_path, "nov24_base.xlsx", "https://www.eia.gov/outlooks/steo/archives/nov24_base.xlsx",
             _workbook(202410, [70.0] * 24, broken=True))
    run = EiaSteoAdapter(tmp_path, {"issues": ["nov24", "oct24"], "outlook": "steo-outlook.html"}).run(run_id="t")
    assert not run.records
    assert sorted(gap.reason.split(":")[0] for gap in run.gaps) == ["issue_not_listed", "layout_unrecognised"]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: monthly values of two issues."""
    return list(EiaSteoAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
