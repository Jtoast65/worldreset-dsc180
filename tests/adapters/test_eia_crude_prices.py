"""EIA WTI spot and CL futures prices: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from eia_workbooks import dnav_workbook

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_crude_prices.adapter import CME_TAG, LSEG_TAG, EiaCrudePricesAdapter
from worldreset.core.models import Record

CAPTURED = datetime(2026, 10, 28, tzinfo=UTC)
# Regular issues on 2024-03-27, 04-03 (a Wednesday) and 04-11 (a Thursday); an off-schedule
# "_data" folder named by its week ending, which adds no release day of its own.
ARCHIVE = "".join(
    f'<a href="/petroleum/supply/weekly/archive/{folder[:4]}/{folder}/wpsr_{folder}.php">x</a>\n'
    for folder in ("2024_03_27", "2024_04_03", "2024_04_05_data", "2024_04_11"))


def _capture(raw_root: Path, filename: str, url: str, body: bytes) -> None:
    record_capture(raw_root, filename, url, body, captured_at=CAPTURED)


def write_sample(raw_root: Path) -> dict[str, Any]:
    _capture(raw_root, "wpsr-archive.html", "https://www.eia.gov/petroleum/supply/weekly/archive/",
             ARCHIVE.encode())
    _capture(raw_root, "RWTCd.xls", "https://www.eia.gov/dnav/pet/hist_xls/RWTCd.xls", dnav_workbook(
        date(2026, 10, 28), date(2026, 11, 4),
        [([("RWTC", "Cushing, OK WTI Spot Price FOB (Dollars per Barrel)")],
          [(date(2024, 3, 25), [81.95]), (date(2024, 3, 28), [83.17]), (date(2024, 4, 1), [83.71]),
           (date(2024, 4, 2), [85.15]), (date(2024, 4, 10), [86.21])])]))
    _capture(raw_root, "RCLC1d.xls", "https://www.eia.gov/dnav/pet/hist_xls/RCLC1d.xls", dnav_workbook(
        date(2024, 4, 10), None,
        [([("RCLC1", "Cushing, OK Crude Oil Future Contract 1 (Dollars per Barrel)")],
          [(date(2024, 4, 1), [83.71]), (date(2024, 4, 2), [""])])]))
    return {"files": ["RWTCd.xls", "RCLC1d.xls"], "archive": "wpsr-archive.html",
            "start_day": "2024-03-25", "end_day": "2024-04-10"}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = EiaCrudePricesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run.records)
    # Monday 03-25: the first release on or after 03-27 is that Wednesday; the end of it, New York.
    assert records["RWTC:2024-03-25"].available_at == datetime(2024, 3, 28, 3, 59, 59, 999999, tzinfo=UTC)
    # Thursday 03-28: on or after 03-30, so the next week's issue (04-03).
    assert records["RWTC:2024-03-28"].payload["release_day"] == "2024-04-03"
    # Tuesday 04-02: on or after 04-04; the "_data" folder is no release, so the Thursday issue.
    assert records["RWTC:2024-04-02"].payload["release_day"] == "2024-04-11"
    assert records["RWTC:2024-04-01"].availability.precision == "day"
    assert records["RCLC1:2024-04-01"].payload == {
        "series": "RCLC1", "name": "Cushing, OK Crude Oil Future Contract 1 (Dollars per Barrel)",
        "trade_date": "2024-04-01", "value": "83.71", "unit": "dollars per barrel",
        "release_day": "2024-04-03", "flag": "first_print_unverified"}
    assert records["RWTC:2024-04-01"].payload["flag"] is None
    # WTI spot is Refinitiv's (LSEG) and the futures NYMEX's (CME): not EIA's public domain.
    assert (records["RWTC:2024-04-01"].license_tag, records["RCLC1:2024-04-01"].license_tag) == (LSEG_TAG, CME_TAG)
    assert "RCLC1:2024-04-02" not in records         # an empty cell: no Record
    # 04-10 needs a release on or after 04-12, which the page does not list yet: a Gap.
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [("RWTC:2024-04-10", "no_release_listed_after_day")]
    assert len(run.records) == 5


def test_a_missing_archive_page_is_a_gap_and_no_price_opens(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    (tmp_path / "wpsr-archive.html").unlink()
    run = EiaCrudePricesAdapter(tmp_path, selection).run(run_id="t")
    assert not run.records
    assert [gap.reason for gap in run.gaps] == ["release_days_unavailable:FileNotFoundError"]


def test_a_price_printed_then_removed_is_a_gap(tmp_path: Path) -> None:
    """EIA's release of 2019-11-14 printed Veterans Day 2019 (RWTC 56.61, RCLC1 56.86 in the
    Wayback copies of 2019-11-18); today's files skip the day. The real cells around it."""
    _capture(tmp_path, "wpsr-archive.html", "https://www.eia.gov/petroleum/supply/weekly/archive/", "".join(
        f'<a href="/petroleum/supply/weekly/archive/2019/{folder}/wpsr_{folder}.php">{folder[-2:]}</a>\n'
        for folder in ("2019_11_14", "2019_11_20")).encode())
    for key, name, before, after in (
            ("RWTC", "Cushing, OK WTI Spot Price FOB (Dollars per Barrel)", 57.02, 56.67),
            ("RCLC1", "Cushing, OK Crude Oil Future Contract 1 (Dollars per Barrel)", 57.24, 56.8)):
        _capture(tmp_path, f"{key}d.xls", f"https://www.eia.gov/dnav/pet/hist_xls/{key}d.xls", dnav_workbook(
            date(2026, 11, 4), None, [([(key, name)], [(date(2019, 11, 8), [before]), (date(2019, 11, 12), [after])])]))
    run = EiaCrudePricesAdapter(tmp_path, {"files": ["RWTCd.xls", "RCLC1d.xls"], "archive": "wpsr-archive.html",
                                           "start_day": "2019-11-08", "end_day": "2019-11-12"}).run(run_id="t")
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("RWTC:2019-11-11", "printed_then_removed"), ("RCLC1:2019-11-11", "printed_then_removed")]
    assert sorted(record.logical_key for record in run.records) == [
        "RCLC1:2019-11-08", "RCLC1:2019-11-12", "RWTC:2019-11-08", "RWTC:2019-11-12"]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: daily prices of the spot and a contract."""
    return list(EiaCrudePricesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
