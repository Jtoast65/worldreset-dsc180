"""ECB euro reference rates: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.ecb_fx.adapter import EcbFxAdapter
from worldreset.core.models import Record

CAPTURED = datetime(2026, 10, 28, 15, 0, tzinfo=UTC)
URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
# The ECB's layout: a row per rate date, newest first, a column per currency, a trailing comma.
HISTORY = (
    "Date,USD,CYP,RUB,ISK,\n"
    "2026-09-01,1.1702,N/A,N/A,160.3,\n"     # after the replay window: still read
    "2022-03-29,1.1003,N/A,N/A,141.1,\n"     # the day after the change to summer time
    "2022-03-25,1.0982,N/A,N/A,140.7,\n"
    "2022-03-02,1.1106,N/A,N/A,142.9,\n"     # the rouble suspended
    "2022-03-01,1.1162,N/A,117.201,142,\n"
    "2017-01-02,1.0465,N/A,64.2,N/A,\n"      # ISK not quoted yet; CYP never inside the window
)


def _zip(text: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("eurofxref-hist.csv", text)
    return buffer.getvalue()


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A history file around the rouble's suspension and the 2022 change to summer time."""
    record_capture(raw_root, "eurofxref-hist.zip", URL, _zip(HISTORY), captured_at=CAPTURED,
                   content_type="application/zip")
    return {"start_day": "2022-03-01", "end_day": "2022-03-29"}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = EcbFxAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run.records)
    # 16:00 Frankfurt: 15:00 UTC in winter, 14:00 UTC from the change of 2022-03-27.
    assert records["USD:2022-03-25"].available_at == datetime(2022, 3, 25, 15, 0, tzinfo=UTC)
    assert records["USD:2022-03-29"].available_at == datetime(2022, 3, 29, 14, 0, tzinfo=UTC)
    assert records["RUB:2022-03-01"].payload == {
        "currency": "RUB", "rate_date": "2022-03-01", "value": "117.201", "unit": "RUB per EUR",
        "kind": "value", "flag": None, "label": "ECB euro reference rate (not a market close)"}
    # A suspension inside the window is a missing value, never 0 or the last rate.
    suspended = records["RUB:2022-03-02"].payload
    assert (suspended["value"], suspended["kind"], suspended["flag"]) == (None, "missing", "not_published")
    # A currency never quoted inside the window gives no Records at all.
    assert not [key for key in records if key.startswith("CYP:")]
    assert run.extras["currencies_never_quoted_in_window"] == ["CYP"]
    assert len(run.records) == 4 * 3 and not run.gaps
    assert run.manifest.complete_coverage_frontier == datetime(2022, 3, 29, 14, 0, tzinfo=UTC)


def test_a_currency_opens_at_its_first_quote_in_the_window(tmp_path: Path) -> None:
    write_sample(tmp_path)
    run = EcbFxAdapter(tmp_path, {"start_day": "2017-01-02", "end_day": "2017-01-02"}).run(run_id="t")
    records = _by_key(run.records)
    # ISK is N/A on 2017-01-02 and first quoted in 2022 (in the real file, on 2018-02-01): a
    # missing Record in 2017 would tell an agent that ISK comes back, so there is none.
    assert "ISK:2017-01-02" not in records
    assert records["RUB:2017-01-02"].payload["value"] == "64.2"
    assert not run.gaps


def test_days_after_the_replay_window_are_read_like_any_other(tmp_path: Path) -> None:
    write_sample(tmp_path)
    run = EcbFxAdapter(tmp_path, {"start_day": "2026-09-01", "end_day": "2026-09-01"}).run(run_id="t")
    assert {key: record.payload["kind"] for key, record in _by_key(run.records).items()} == {
        "USD:2026-09-01": "value", "RUB:2026-09-01": "missing", "ISK:2026-09-01": "value"}


@pytest.mark.parametrize("row", [
    "2022-03-25,1.0982,N/A,\n",               # cut short
    "2022-03-25,1.0982,N/A,,140.7,\n",        # an empty cell where a rate or N/A belongs
])
def test_an_unreadable_row_is_raw_only_never_a_missing_value(tmp_path: Path, row: str) -> None:
    history = HISTORY.replace("2022-03-25,1.0982,N/A,N/A,140.7,\n", row)
    record_capture(tmp_path, "eurofxref-hist.zip", URL, _zip(history), captured_at=CAPTURED,
                   content_type="application/zip")
    run = EcbFxAdapter(tmp_path, {"start_day": "2022-03-01", "end_day": "2022-03-29"}).run(run_id="t")
    assert not [key for key in _by_key(run.records) if key.endswith(":2022-03-25")]
    assert [gap.reason for gap in run.gaps] == ["row_does_not_fit_file"]


def test_a_missing_history_file_is_a_gap(tmp_path: Path) -> None:
    run = EcbFxAdapter(tmp_path, {"start_day": "2022-03-01", "end_day": "2022-03-02"}).run(run_id="t")
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("eurofxref-hist.zip", "capture_unavailable:FileNotFoundError")]
    assert not run.records and run.manifest.complete_coverage_frontier is None


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: reference rates, one of them missing."""
    return list(EcbFxAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
