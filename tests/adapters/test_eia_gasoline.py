"""EIA weekly retail gasoline prices: Records, Available-at and Gaps from small Raw captures.

The release-day cases rebuild archived copies of ``pswrgvwall.xls`` from their real cells
(Release Date, latest week, the U.S. regular price) and use the Archive's real listing rows of
those weeks.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from eia_workbooks import dnav_workbook

from worldreset.adapters._eia.calendar import is_business_day
from worldreset.adapters._eia.wayback import LISTING_FIELDS, copy_time, copy_url, listing_url
from worldreset.adapters.capture import record_capture
from worldreset.adapters.eia_gasoline.adapter import EiaGasolineAdapter, calendar_release_day
from worldreset.core.models import Record

URL = "https://www.eia.gov/petroleum/gasdiesel/xls/pswrgvwall.xls"
US = "EMM_EPMR_PTE_NUS_DPG"
SERIES = [(US, "Weekly U.S. Regular All Formulations Retail Gasoline Prices  (Dollars per Gallon)"),
          ("EMM_EPMR_PTE_SCO_DPG", "Weekly Colorado Regular All Formulations Retail Gasoline Prices  (Dollars per Gallon)")]
ROWS = [(date(2024, 5, 20), [3.594, ""]),       # an empty cell: no Record
        (date(2024, 5, 27), [3.592, 3.211]),    # Memorial Day: released Tuesday 17:00
        (date(2025, 3, 31), [3.135, 2.912]),    # the last Monday release
        (date(2025, 4, 7), [3.256, 3.003]),     # the first Tuesday 10:00 release
        (date(2025, 5, 26), [3.149, 2.999])]    # Memorial Day in the Tuesday era: Wednesday
CAPTURED = datetime(2026, 10, 28, tzinfo=UTC)


def _capture(raw_root: Path, filename: str, url: str, body: bytes, final_url: str | None = None) -> None:
    record_capture(raw_root, filename, url, body, captured_at=CAPTURED, final_url=final_url)


def _listing(raw_root: Path, rows: list[tuple[str, str, str]]) -> str:
    """The Archive's listing of pswrgvwall.xls captures as acquire.py saves it."""
    _capture(raw_root, "wayback/cdx.json", listing_url(URL, start="20170101", end="20260907"),
             json.dumps([LISTING_FIELDS, *map(list, rows)]).encode())
    return "wayback/cdx.json"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Today's workbook, and an archived copy whose latest week is 2025-04-07, which states a
    Wednesday release: later than the calendar's Tuesday, so that day stands."""
    _capture(raw_root, "pswrgvwall.xls", URL,
             dnav_workbook(date(2025, 5, 28), date(2025, 6, 3), [(SERIES, ROWS)]))
    _capture(raw_root, "wayback/20250409160000/pswrgvwall.xls", copy_url("20250409160000", URL),
             dnav_workbook(date(2025, 4, 9), date(2025, 4, 15), [(SERIES, ROWS[:4])]))
    return {"file": "pswrgvwall.xls", "copies": ["wayback/20250409160000/pswrgvwall.xls"],
            "listing": _listing(raw_root, [("20250409160000", "SYNTHETICCOPYDIGEST", "200")]),
            "start_day": "2024-05-20", "end_day": "2025-06-01"}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = EiaGasolineAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run.records)
    # The calendar: Monday 17:00 New York, Tuesday after a holiday Monday.
    assert records[f"{US}:2025-03-31"].available_at == datetime(2025, 3, 31, 21, 0, tzinfo=UTC)
    assert records[f"{US}:2024-05-27"].available_at == datetime(2024, 5, 28, 21, 0, tzinfo=UTC)
    # The Tuesday era: the business day after the survey Monday, at 10:00; Wednesday after a holiday.
    assert records[f"{US}:2025-05-26"].available_at == datetime(2025, 5, 28, 14, 0, tzinfo=UTC)
    assert records[f"{US}:2025-05-26"].payload["release_day"] == "2025-05-28"   # today's file says so too
    copied = records[f"{US}:2025-04-07"]
    assert copied.available_at == datetime(2025, 4, 9, 14, 0, tzinfo=UTC)
    assert copied.availability.reference == f"{copy_url('20250409160000', URL)}#release_date=2025-04-09"
    assert records[f"{US}:2025-03-31"].payload["flag"] == "release_day_from_calendar"
    assert copied.payload == {"series": US, "name": SERIES[0][1].replace("  ", " "), "week": "2025-04-07",
                              "value": "3.256", "unit": "dollars per gallon", "release_day": "2025-04-09",
                              "flag": None}
    # An empty cell is no Record; every other cell is one.
    assert "EMM_EPMR_PTE_SCO_DPG:2024-05-20" not in records and len(run.records) == 9
    assert run.extras["blank_cells_in_range"] == 1 and not run.gaps


# Real copies (Wayback time, Release Date, Next Release Date, the U.S. regular prices up to the
# copy's latest week) and the Archive's real listing rows of their weeks.
JUNE_13 = ("20220614181854", date(2022, 6, 13), date(2022, 6, 21),
           [(date(2022, 6, 6), 4.876), (date(2022, 6, 13), 5.006)])
JUNE_27 = ("20220630120258", date(2022, 6, 29), date(2022, 7, 5),
           [(date(2022, 6, 13), 5.006), (date(2022, 6, 20), 4.962), (date(2022, 6, 27), 4.872)])
JUNE_2022 = [("20220607092523", "B2TD4YRWAYYJUFOKTQE27RPXHEV6GXOT", "200"),
             ("20220613180401", "B2TD4YRWAYYJUFOKTQE27RPXHEV6GXOT", "-"),
             ("20220614181854", "76JCU2GMMAAYIMZ6XHBP2YDDOR6EMCIG", "200"),
             ("20220616191047", "76JCU2GMMAAYIMZ6XHBP2YDDOR6EMCIG", "200"),
             ("20220621070702", "76JCU2GMMAAYIMZ6XHBP2YDDOR6EMCIG", "-"),
             ("20220624085730", "76JCU2GMMAAYIMZ6XHBP2YDDOR6EMCIG", "-"),
             ("20220629114426", "76JCU2GMMAAYIMZ6XHBP2YDDOR6EMCIG", "-"),
             ("20220630120258", "OBNOIGDCT4UFI6CKD4EMKCG4UUJCSR5N", "200")]
NOV_2019 = [("20191105220046", "ESS5AYJH3SAFQF2P52TRFCCURXY6CMIT", "200"),
            ("20191111212540", "ESS5AYJH3SAFQF2P52TRFCCURXY6CMIT", "-"),
            ("20191112220304", "ESS5AYJH3SAFQF2P52TRFCCURXY6CMIT", "-"),
            ("20191113224021", "W264KF4DGZH7AUSD5NY6ZL4XUQT5D2EP", "200")]
NOV_2020 = [("20201110115238", "DDHNHS2FCMTL4HFFYDYEFYWOFJ6GKJGW", "200"),
            ("20201117155847", "DDHNHS2FCMTL4HFFYDYEFYWOFJ6GKJGW", "-"),
            ("20201118162648", "766LOJSZ5JHB53FRCAZHC4O6KUHZD7B4", "200")]


def _stated(stamp: str, day: str, absent: str | None = None) -> str:
    return f"{copy_url(stamp, URL)}#release_date={day}" + (f";week_absent_at={absent}" if absent else "")


def _calendar(week: str) -> str:
    return f"{URL}#week={week};release_day_from_calendar"


RELEASE_DAYS = [
    # EIA published 2022-06-20 together with 2022-06-27, on 2022-06-29 at 17:00 (its statement of
    # that day); the file with 06-13 as its latest week was still served on the 29th at 07:44.
    pytest.param([JUNE_13, JUNE_27], JUNE_2022, "2022-06-20", datetime(2022, 6, 29, 21, tzinfo=UTC),
                 "release_day_from_later_week", _stated("20220630120258", "2022-06-29", "20220629114426"),
                 id="out-with-a-later-week"),
    pytest.param([JUNE_13, JUNE_27], JUNE_2022, "2022-06-27", datetime(2022, 6, 29, 21, tzinfo=UTC),
                 None, _stated("20220630120258", "2022-06-29"), id="cell-later-than-calendar-2022"),
    # The Archive answers some requests with another capture (20170111231812 serves
    # 20170118234023): the copy's time is the one it was served from, here the 06-30 copy.
    pytest.param([JUNE_13, ("20220620120000", *JUNE_27[1:], JUNE_27[0])], JUNE_2022, "2022-06-20",
                 datetime(2022, 6, 29, 21, tzinfo=UTC), "release_day_from_later_week",
                 _stated("20220630120258", "2022-06-29", "20220629114426"), id="redirected-copy"),
    # No copy of the week's own file: the first copy with it is a later week's, and the old file
    # was last seen at 14:04 on the calendar day itself, so the calendar day stands.
    pytest.param([JUNE_27], JUNE_2022, "2022-06-13", datetime(2022, 6, 13, 21, tzinfo=UTC),
                 "release_day_from_calendar", _calendar("2022-06-13"), id="own-copy-missing"),
    pytest.param([("20201118162648", date(2020, 11, 17), date(2020, 11, 23),
                   [(date(2020, 11, 9), 2.096), (date(2020, 11, 16), 2.111)])], NOV_2020, "2020-11-16",
                 datetime(2020, 11, 17, 22, tzinfo=UTC), None, _stated("20201118162648", "2020-11-17"),
                 id="cell-later-than-calendar-2020"),
    # Holiday weeks whose cell names the holiday Monday: the file came out the next day (the
    # older file was still served on it), so the calendar's Tuesday stands.
    pytest.param([("20191113224021", date(2019, 11, 11), date(2019, 11, 18),
                   [(date(2019, 11, 4), 2.605), (date(2019, 11, 11), 2.615)])], NOV_2019, "2019-11-11",
                 datetime(2019, 11, 12, 22, tzinfo=UTC), "release_day_from_calendar", _calendar("2019-11-11"),
                 id="holiday-cell-veterans-day-2019"),
    pytest.param([("20190123080718", date(2019, 1, 21), date(2019, 1, 28),
                   [(date(2019, 1, 14), 2.247), (date(2019, 1, 21), 2.251)])], [], "2019-01-21",
                 datetime(2019, 1, 22, 22, tzinfo=UTC), "release_day_from_calendar", _calendar("2019-01-21"),
                 id="holiday-cell-mlk-2019"),
    pytest.param([("20200527075842", date(2020, 5, 25), date(2020, 6, 1),
                   [(date(2020, 5, 18), 1.878), (date(2020, 5, 25), 1.96)])], [], "2020-05-25",
                 datetime(2020, 5, 26, 21, tzinfo=UTC), "release_day_from_calendar", _calendar("2020-05-25"),
                 id="holiday-cell-memorial-day-2020"),
    pytest.param([("20200909044838", date(2020, 9, 7), date(2020, 9, 14),
                   [(date(2020, 8, 31), 2.222), (date(2020, 9, 7), 2.211)])], [], "2020-09-07",
                 datetime(2020, 9, 8, 21, tzinfo=UTC), "release_day_from_calendar", _calendar("2020-09-07"),
                 id="holiday-cell-labor-day-2020"),
]


@pytest.mark.parametrize(("copies", "listing", "week", "opens", "flag", "reference"), RELEASE_DAYS)
def test_the_release_day_is_the_latest_day_the_evidence_allows(
    tmp_path: Path, copies: list[tuple[Any, ...]], listing: list[tuple[str, str, str]], week: str,
    opens: datetime, flag: str | None, reference: str,
) -> None:
    filenames = []
    for stamp, release, following, prices, *served_from in copies:
        filenames.append(f"wayback/{stamp}/pswrgvwall.xls")
        _capture(tmp_path, filenames[-1], copy_url(stamp, URL),
                 dnav_workbook(release, following, [(SERIES[:1], [(day, [value]) for day, value in prices])]),
                 final_url=copy_url(served_from[0], URL) if served_from else None)
    # Today's workbook prints every week again with the same values (EIA does not revise them).
    printed = sorted({row for copy in copies for row in copy[3]})
    _capture(tmp_path, "pswrgvwall.xls", URL, dnav_workbook(
        date(2026, 11, 4), date(2026, 11, 10), [(SERIES[:1], [(day, [value]) for day, value in printed])]))
    selection = {"file": "pswrgvwall.xls", "copies": filenames, "listing": _listing(tmp_path, listing),
                 "start_day": week, "end_day": week}
    run = EiaGasolineAdapter(tmp_path, selection).run(run_id="t")
    [record] = run.records
    assert (record.available_at, record.payload["flag"], record.availability.reference) == (opens, flag, reference)
    assert not run.gaps


@pytest.mark.parametrize("body", [
    bytes(64 * 1024),           # Wayback's 20221101090404 copy: 6,454,272 zero bytes as EIA served them
    (Path(__file__).parents[2] / "samples/eia-gasoline/EMM_EPMR_PTE_NUS_DPGw.xls").read_bytes()[:64_000],
], ids=["all-zero", "cut-off"])
def test_an_unreadable_copy_is_a_gap_and_its_weeks_fall_back_to_the_calendar(tmp_path: Path, body: bytes) -> None:
    selection = write_sample(tmp_path)
    _capture(tmp_path, "wayback/20221101090404/pswrgvwall.xls", copy_url("20221101090404", URL), body)
    selection["copies"] = ["wayback/20221101090404/pswrgvwall.xls"]
    run = EiaGasolineAdapter(tmp_path, selection).run(run_id="t")
    assert [gap.reason for gap in run.gaps] == ["copy_unavailable:ValueError"]
    week = _by_key(run.records)[f"{US}:2025-04-07"]
    assert week.available_at == datetime(2025, 4, 8, 14, 0, tzinfo=UTC)
    assert week.payload["flag"] == "release_day_from_calendar" and len(run.records) == 9


def test_a_missing_copy_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["copies"] = ["wayback/20250409160000/missing.xls"]
    run = EiaGasolineAdapter(tmp_path, selection).run(run_id="t")
    assert [gap.reason for gap in run.gaps] == ["copy_unavailable:FileNotFoundError"]


def test_the_calendar_moves_a_release_past_holidays() -> None:
    assert calendar_release_day(date(2025, 9, 1)) == date(2025, 9, 3)       # Labor Day, Tuesday era
    assert calendar_release_day(date(2019, 1, 21)) == date(2019, 1, 22)     # MLK Day, Monday era
    assert calendar_release_day(date(2025, 4, 14)) == date(2025, 4, 15)
    # Inauguration Day closes EIA's offices (Washington, DC area): 2021-01-20 was a Wednesday.
    assert not is_business_day(date(2021, 1, 20)) and is_business_day(date(2021, 1, 21))


def test_a_copy_is_dated_by_the_capture_the_archive_served() -> None:
    # The real redirect: the request for 20170111231812 is answered with this capture.
    served = "https://web.archive.org/web/20170118234023id_/http://www.eia.gov/petroleum/gasdiesel/xls/pswrgvwall.xls"
    assert copy_time(served) == datetime(2017, 1, 18, 23, 40, 23, tzinfo=UTC)


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: weekly prices."""
    return list(EiaGasolineAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def test_wayback_requests_are_paced_and_retried_when_refused() -> None:
    import httpx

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


@pytest.mark.parametrize(("status", "skipped"), [(404, True), (403, True), (429, False), (503, False)])
def test_a_copy_the_archive_no_longer_serves_is_skipped_but_a_refused_one_stops_the_run(
        tmp_path: Path, monkeypatch: Any, status: int, skipped: bool) -> None:
    import httpx

    from worldreset.adapters._eia import wayback

    def refuse(*args: Any, **kwargs: Any) -> None:
        request = httpx.Request("GET", args[2])
        raise httpx.HTTPStatusError(str(status), request=request, response=httpx.Response(status, request=request))

    monkeypatch.setattr(wayback, "capture_url", refuse)
    monkeypatch.setattr(wayback, "PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(wayback, "RETRY_WAITS", (0.0,) * 5)
    if skipped:
        assert wayback.capture_copy(tmp_path, "https://www.eia.gov/x", "20200101000000", "x.html") is None
    else:
        with pytest.raises(httpx.HTTPStatusError):
            wayback.capture_copy(tmp_path, "https://www.eia.gov/x", "20200101000000", "x.html")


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
