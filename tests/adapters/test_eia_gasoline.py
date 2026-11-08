"""EIA weekly retail gasoline prices: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from eia_workbooks import dnav_workbook

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_gasoline.adapter import EiaGasolineAdapter, calendar_release_day
from worldreset.core.models import Record

URL = "https://www.eia.gov/petroleum/gasdiesel/xls/pswrgvwall.xls"
SERIES = [("EMM_EPMR_PTE_NUS_DPG", "Weekly U.S. Regular All Formulations Retail Gasoline Prices  (Dollars per Gallon)"),
          ("EMM_EPMR_PTE_SCO_DPG", "Weekly Colorado Regular All Formulations Retail Gasoline Prices  (Dollars per Gallon)")]
ROWS = [(date(2024, 5, 20), [3.594, ""]),       # an empty cell: no Record
        (date(2024, 5, 27), [3.592, 3.211]),    # Memorial Day: released Tuesday 17:00
        (date(2025, 3, 31), [3.135, 2.912]),    # the last Monday release
        (date(2025, 4, 7), [3.256, 3.003]),     # the first Tuesday 10:00 release
        (date(2025, 5, 26), [3.149, 2.999])]    # Memorial Day in the Tuesday era: Wednesday


def _capture(raw_root: Path, filename: str, url: str, body: bytes) -> None:
    record_capture(raw_root, filename, url, body, captured_at=datetime(2026, 10, 28, tzinfo=UTC),
                   content_type="application/vnd.ms-excel")


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Today's workbook, and an archived copy whose latest week is 2025-04-07, released on a
    Wednesday (a day the calendar would not give, to show the copy decides)."""
    _capture(raw_root, "pswrgvwall.xls", URL,
             dnav_workbook(date(2025, 5, 28), date(2025, 6, 3), [(SERIES, ROWS)]))
    _capture(raw_root, "wayback/20250409160000/pswrgvwall.xls",
             f"https://web.archive.org/web/20250409160000id_/{URL}",
             dnav_workbook(date(2025, 4, 9), date(2025, 4, 15), [(SERIES, ROWS[:4])]))
    return {"file": "pswrgvwall.xls", "copies": ["wayback/20250409160000/pswrgvwall.xls"],
            "start_day": "2024-05-20", "end_day": "2025-06-01"}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = EiaGasolineAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run.records)
    us = "EMM_EPMR_PTE_NUS_DPG"
    # The calendar: Monday 17:00 New York, Tuesday after a holiday Monday.
    assert records[f"{us}:2025-03-31"].available_at == datetime(2025, 3, 31, 21, 0, tzinfo=UTC)
    assert records[f"{us}:2024-05-27"].available_at == datetime(2024, 5, 28, 21, 0, tzinfo=UTC)
    # The Tuesday era: the business day after the survey Monday, at 10:00; Wednesday after a holiday.
    assert records[f"{us}:2025-05-26"].available_at == datetime(2025, 5, 28, 14, 0, tzinfo=UTC)
    assert records[f"{us}:2025-05-26"].payload["release_day"] == "2025-05-28"   # today's file says so too
    # An archived copy's Release Date cell decides the day of its latest week.
    copied = records[f"{us}:2025-04-07"]
    assert copied.available_at == datetime(2025, 4, 9, 14, 0, tzinfo=UTC)
    assert copied.payload["flag"] is None and "web.archive.org" in copied.availability.reference
    assert records[f"{us}:2025-03-31"].payload["flag"] == "release_day_from_calendar"
    assert copied.payload == {"series": us, "name": SERIES[0][1].replace("  ", " "), "week": "2025-04-07",
                              "value": "3.256", "unit": "dollars per gallon", "release_day": "2025-04-09",
                              "flag": None}
    # An empty cell is no Record; every other cell is one.
    assert "EMM_EPMR_PTE_SCO_DPG:2024-05-20" not in records and len(run.records) == 9
    assert run.extras["blank_cells_in_range"] == 1 and not run.gaps


def test_the_calendar_moves_a_release_past_holidays() -> None:
    assert calendar_release_day(date(2025, 9, 1)) == date(2025, 9, 3)       # Labor Day, Tuesday era
    assert calendar_release_day(date(2019, 1, 21)) == date(2019, 1, 22)     # MLK Day, Monday era
    assert calendar_release_day(date(2025, 4, 14)) == date(2025, 4, 15)


def test_a_missing_copy_is_a_gap_and_its_weeks_fall_back_to_the_calendar(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["copies"] = ["wayback/20250409160000/missing.xls"]
    run = EiaGasolineAdapter(tmp_path, selection).run(run_id="t")
    assert [gap.reason for gap in run.gaps] == ["copy_unavailable:FileNotFoundError"]
    week = _by_key(run.records)["EMM_EPMR_PTE_NUS_DPG:2025-04-07"]
    assert week.available_at == datetime(2025, 4, 8, 14, 0, tzinfo=UTC)
    assert week.payload["flag"] == "release_day_from_calendar"


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: weekly prices."""
    return list(EiaGasolineAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def test_wayback_requests_are_paced_and_retried_when_refused() -> None:
    import httpx
    import pytest

    from worldreset.adapters._eia import wayback

    waits: list[float] = []
    outcomes = [httpx.ConnectError("refused"), httpx.ConnectError("refused"), "copy"]

    def call() -> str:
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    assert wayback._politely(call, sleep=waits.append) == "copy"
    pause, first, second = wayback.PAUSE_SECONDS, *wayback.RETRY_WAITS[:2]
    assert waits == [pause, first, pause, second, pause]
    # A plain 404 is not retried.
    request = httpx.Request("GET", "https://web.archive.org/x")
    missing = httpx.HTTPStatusError("404", request=request, response=httpx.Response(404, request=request))

    def gone() -> str:
        raise missing

    waits.clear()
    with pytest.raises(httpx.HTTPStatusError):
        wayback._politely(gone, sleep=waits.append)
    assert waits == [pause]


def test_a_copy_the_archive_keeps_cutting_off_is_skipped(tmp_path: Path, monkeypatch: Any) -> None:
    import httpx

    from worldreset.adapters._eia import wayback

    tries: list[str] = []

    def cut_off(*args: Any, **kwargs: Any) -> None:
        tries.append(args[2])
        raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")

    monkeypatch.setattr(wayback, "capture_url", cut_off)
    monkeypatch.setattr(wayback, "PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(wayback, "RETRY_WAITS", (0.0,) * 5)
    assert wayback.capture_copy(tmp_path, "https://www.eia.gov/x", "20200101000000", "x.html") is None
    assert len(tries) == wayback.CUT_OFF_TRIES
