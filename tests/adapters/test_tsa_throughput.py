"""TSA checkpoint throughput: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.tsa_throughput.adapter import TsaThroughputAdapter
from worldreset.core.models import TOMBSTONE, Record

FIRST_2024 = """<table><thead><tr><th>Date</th><th>2024</th><th>2023</th></tr></thead>
<tr><td>12/1/2024</td><td>3,087,393</td><td>2,000,000</td></tr>
<tr><td>12/2/2024</td><td>111</td><td></td></tr></table>"""

REVISED_2024 = """<table><thead><tr><th>Date</th><th>2024</th><th>2023</th></tr></thead>
<tr><td>12/1/2024</td><td>3,088,836</td><td>2,000,000</td></tr></table>"""

PAGE_2020 = """<table><tr><td><strong>Date</strong></td>
<td><strong>Total Traveler Throughput</strong></td>
<td><strong>Total Traveler Throughput (1 Year Ago - Same Weekday)</strong></td></tr>
<tr><td>3/19/2020</td><td>623,608</td><td>2,439,912</td></tr></table>"""

PAGE_2025 = """<table><thead><tr><th>Date</th><th>Numbers</th></tr></thead>
<tr><td>12/22/2025</td><td>2,111,000</td></tr></table>"""

LABELED_2021 = """<table><thead><tr><th>Date</th><th>2021 Traveler Throughput</th>
<th>2020 Traveler Throughput</th><th>2019 Traveler Throughput</th></tr></thead>
<tr><td>6/14/2021</td><td>1,000</td><td>2,000</td><td>3,000</td></tr></table>"""

YEARS_2022 = """<table><tr><th>Date</th><th>2022</th><th>2021</th><th>2020</th><th>2019</th></tr>
<tr><td>6/14/2022</td><td>4</td><td>3</td><td>2</td><td>1</td></tr></table>"""

YEARS_2023 = """<table><tr><th>Date</th><th>2023</th><th>2022</th><th>2021</th><th>2020</th><th>2019</th></tr>
<tr><td>6/14/2023</td><td>5</td><td>4</td><td>3</td><td>2</td><td>1</td></tr></table>"""

PROSE = "<p>3/19/2020 623,608 2,439,912</p>"

UNKNOWN = "<table><tr><td>Hello</td><td>1</td></tr></table>"

HOLIDAY_LATER = """<table><thead><tr><th>Date</th><th>Numbers</th></tr></thead>
<tr><td>12/23/2025</td><td>1,500,000</td></tr>
<tr><td>12/22/2025</td><td>2,111,000</td></tr></table>"""


def _save(raw_root: Path, filename: str, body: str) -> None:
    record_capture(raw_root, filename, f"https://example.test/{filename}", body.encode(),
                   captured_at=datetime(1999, 1, 1, tzinfo=UTC), content_type="text/html")


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A 2024 revision, the 2020 table, and a 2025 page that does not delete 2024."""
    _save(raw_root, "volumes/2024-first.html", FIRST_2024)
    _save(raw_root, "volumes/2024-revised.html", REVISED_2024)
    _save(raw_root, "volumes/2020.html", PAGE_2020)
    _save(raw_root, "volumes/2025.html", PAGE_2025)
    return {"snapshots": [
        {"filename": "volumes/2020.html", "captured_at": "2020-03-21T02:03:24Z",
         "url": "https://example.test/volumes/2020.html"},
        {"filename": "volumes/2024-first.html", "captured_at": "2024-12-02T16:08:32Z",
         "url": "https://example.test/volumes/2024-first.html"},
        {"filename": "volumes/2024-revised.html", "captured_at": "2024-12-24T05:51:22Z",
         "url": "https://example.test/volumes/2024-revised.html"},
        {"filename": "volumes/2025.html", "captured_at": "2025-12-24T02:34:08Z",
         "url": "https://example.test/volumes/2025.html"},
    ]}


def _rows(records: list[Record]) -> dict[tuple[str, str], Record]:
    return {(record.logical_key, record.vintage_key): record
            for record in records if record.payload_kind != TOMBSTONE}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = TsaThroughputAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    rows = _rows(list(run.records))
    first = rows[("2024-12-01", "2024-12-02T16:08:32Z")]
    revised = rows[("2024-12-01", "2024-12-24T05:51:22Z")]
    assert first.available_at == datetime(2024, 12, 2, 16, 8, 32, tzinfo=UTC)
    assert first.payload["travelers"] == 3087393 and first.payload["first_captured"] is True
    assert revised.available_at == datetime(2024, 12, 24, 5, 51, 22, tzinfo=UTC)
    assert revised.payload["travelers"] == 3088836 and revised.payload["first_captured"] is False
    prior = (date(2024, 12, 1) - timedelta(days=364)).isoformat()
    assert prior != "2023-12-01"
    assert rows[(prior, "2024-12-02T16:08:32Z")].payload["travelers"] == 2000000
    assert rows[("2020-03-19", "2020-03-21T02:03:24Z")].payload["travelers"] == 623608
    assert rows[("2025-12-22", "2025-12-24T02:34:08Z")].payload["first_captured"] is True
    deleted = [record for record in run.records if record.payload_kind == TOMBSTONE]
    assert [record.logical_key for record in deleted] == ["2024-12-02"]
    assert "2024-12-01" not in [record.logical_key for record in deleted]
    assert run.gaps == ()


def test_each_layout_parses_and_an_unknown_page_does_not_delete(tmp_path: Path) -> None:
    pages = {
        "volumes/2021.html": LABELED_2021, "volumes/2022.html": YEARS_2022,
        "volumes/2023.html": YEARS_2023, "volumes/prose.html": PROSE,
        "volumes/unknown.html": UNKNOWN,
    }
    for filename, body in pages.items():
        _save(tmp_path, filename, body)
    stamps = {
        "volumes/2021.html": "2021-06-15T02:00:00Z",
        "volumes/2022.html": "2022-06-15T04:00:00Z",
        "volumes/2023.html": "2023-06-15T00:00:00Z",
        "volumes/prose.html": "2020-03-21T03:00:00Z",
        "volumes/unknown.html": "2023-06-16T00:00:00Z",
    }
    selection = {"snapshots": [{"filename": name, "captured_at": stamp, "url": "https://example.test/" + name}
                               for name, stamp in stamps.items()]}
    run = TsaThroughputAdapter(tmp_path, selection).run(run_id="layouts")
    found = {record.payload["date"]: record.payload["travelers"]
             for record in run.records if record.payload_kind != TOMBSTONE}
    assert found["2021-06-14"] == 1000
    assert found[(date(2021, 6, 14) - timedelta(days=364)).isoformat()] == 2000
    assert found[(date(2021, 6, 14) - timedelta(days=728)).isoformat()] == 3000
    assert found["2022-06-14"] == 4 and found["2023-06-14"] == 5
    assert found["2020-03-19"] == 623608
    assert any(gap.reason == "unknown_layout" for gap in run.gaps)
    assert not [record for record in run.records if record.payload_kind == TOMBSTONE]


def test_a_day_opens_when_a_later_page_first_holds_it(tmp_path: Path) -> None:
    _save(tmp_path, "volumes/early.html", PAGE_2025)
    _save(tmp_path, "volumes/later.html", HOLIDAY_LATER)
    selection = {"dates": ["2025-12-23"], "snapshots": [
        {"filename": "volumes/early.html", "captured_at": "2025-12-24T02:34:08Z",
         "url": "https://example.test/early"},
        {"filename": "volumes/later.html", "captured_at": "2025-12-28T04:02:13Z",
         "url": "https://example.test/later"},
    ]}
    run = TsaThroughputAdapter(tmp_path, selection).run(run_id="holiday")
    assert len(run.records) == 1
    record = run.records[0]
    assert record.payload["date"] == "2025-12-23"
    assert record.payload["travelers"] == 1500000
    assert record.payload["first_captured"] is True
    assert record.available_at == datetime(2025, 12, 28, 4, 2, 13, tzinfo=UTC)


def test_a_missing_file_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["snapshots"].append({"filename": "volumes/missing.html",
                                   "captured_at": "2026-01-02T00:00:00Z"})
    run = TsaThroughputAdapter(tmp_path, selection).run(run_id="missing")
    assert any(gap.reason == "snapshot_invalid" and gap.locator == "volumes/missing.html"
               for gap in run.gaps)
    assert any(record.logical_key == "2024-12-01" for record in run.records)


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample."""
    return list(TsaThroughputAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
