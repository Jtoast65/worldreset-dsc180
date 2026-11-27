"""ECB SPF on real captures: the sample (samples/ecb-spf: today's by-round zip, which holds every
round since 1999Q1, the ECB's round calendar and the Archive's listing), its rounds checked against
the ECB's own averages, and Archive copies of the zip holding real rounds as the copies of
2019-01-24 and 2019-04-10 print them (real lines where they differ from today's)."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import numpy
import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.ecb_spf.acquire import acquire
from worldreset.adapters.ecb_spf.adapter import EcbSpfAdapter, consensus_payload, parse_round
from worldreset.adapters.wayback import CDX, LISTING_FIELDS
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "ecb-spf"
ZIP = "SPF_individual_forecasts_by_round.zip"
DATES = "SPF_rounds_dates.pdf"
FILES = "https://www.ecb.europa.eu/stats/prices/indic/forecast/shared/files/"
ARCHIVED = FILES + "SPF_individual_forecasts.zip"
COPY = "wayback/20190615180611/SPF_individual_forecasts.zip"
COPY_URL = "https://web.archive.org/web/20190615180611id_/" + ARCHIVED
# The origin's Last-Modified of the Archive's copies of 2019-06-15 and 2021-01-28: the zip as
# published with 2019Q2 (results day 2019-04-11), and an edition that relabels it.
AS_PUBLISHED, RELABELLED = "Wed, 10 Apr 2019 14:35:42 GMT", "Thu, 21 Jan 2021 12:09:09 GMT"
# The editions of the zip of 2019-01-24 and 2019-04-10, as the Archive's copies of 2019-03-16 and
# 2019-06-15 hold them (their origin Last-Modified).
EDITION_2019_01, EDITION_2019_04 = "Thu, 24 Jan 2019 15:27:45 GMT", AS_PUBLISHED
SHOWN_2019_06_15 = datetime(2019, 6, 15, 18, 6, 11, tzinfo=UTC)
CAPTURED = datetime(2026, 11, 13, tzinfo=UTC)
SAMPLE_SELECTION = json.loads((SAMPLE / "selection.json").read_text())
# Real lines of 2019Q2.csv in the Archive's copy of the zip of 2019-06-15 (origin Last-Modified
# 2019-04-10): the HICP and unemployment targets one year ahead of the latest data the survey
# gave, February and January 2020. Today's zip labels the same replies 2020Mar and 2020Feb.
FIRST_PRINT_2019Q2 = (
    "INFLATION EXPECTATIONS; YEAR-ON-YEAR CHANGE IN HICP,,,,,,,,,,,,,,,,,,,,,,,\r\n"
    "TARGET_PERIOD,FCT_SOURCE,POINT,TN1_0,FN1_0TN0_6,FN0_5TN0_1,F0_0T0_4,F0_5T0_9,F1_0T1_4,"
    "F1_5T1_9,F2_0T2_4,F2_5T2_9,F3_0T3_4,F3_5T3_9,F4_0,,,,,,,,,\r\n"
    "2020Feb,1,1.6,,,1,2,9,36,40,8,3,1,,,,,,,,,,,\r\n"
    "2020Feb,2,1.4,0,0,0,0,0,40,60,0,0,0,0,0,,,,,,,,,\r\n"
    "2020Feb,4,1.6,2.5,2.5,5,10,15,20,20,15,7.5,2.5,0,0,,,,,,,,,\r\n"
    ",,,,,,,,,,,,,,,,,,,,,,,\r\n"
    "EXPECTED UNEMPLOYMENT RATE; PERCENTAGE OF LABOUR FORCE,,,,,,,,,,,,,,,,,,,,,,,\r\n"
    "TARGET_PERIOD,FCT_SOURCE,POINT,T5_5,F5_5T5_9,F6_0T6_4,F6_5T6_9,F7_0T7_4,F7_5T7_9,F8_0T8_4,"
    "F8_5T8_9,F9_0T9_4,F9_5T9_9,F10_0T10_4,F10_5T10_9,F11_0T11_4,F11_5T11_9,F12_0T12_4,"
    "F12_5T12_9,F13_0T13_4,F13_5T13_9,F14_0T14_4,F14_5T14_9,F15_0\r\n"
    "2020Jan,1,7.6,,,1,3,15,38,22,12,6,2,1,,,,,,,,,,\r\n"
    "2020Jan,2,8,0,0,0,0,0,50,50,0,0,0,0,0,0,0,0,0,0,0,0,0,0\r\n"
)
# The same replies as the edition of 2021-01-21 and today's zip label them.
RELABELLED_2019Q2 = FIRST_PRINT_2019Q2.replace("2020Feb", "2020Mar").replace("2020Jan", "2020Feb")
# Forecaster 39's HICP 2018 reply in 2018Q1: today's zip, and the edition of 2019-01-24 (the
# Archive's copy of 2019-03-16), whose distribution the ECB replaced by 2019-04-10.
REPLY_39_TODAY = "2018,39,1.5,,,,3,7,30,40,15,5,,,,,,,,,,,,"
REPLY_39_2019_01 = "2018,39,1.5,,,,5,15,35,40,5,,,,,,,,,,,,,"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample (samples/ecb-spf); its selection."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the real sample: two rounds' consensus rows."""
    return list(EcbSpfAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def _run(raw_root: Path, start: str, end: str, **selection: Any) -> AdapterRun:
    """A run over these rounds; the Archive's listing and copies are the sample's (none) unless
    ``selection`` names others."""
    return EcbSpfAdapter(raw_root, {**SAMPLE_SELECTION, "start_round": start, "end_round": end,
                                    **selection}).run(run_id="t")


def _by_key(run: AdapterRun) -> dict[str, Record]:
    return {record.logical_key: record for record in run.records}


def _zip(members: dict[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, body in members.items():
            archive.writestr(name, body)
    return buffer.getvalue()


def _member(name: str) -> bytes:
    """A round's CSV as today's zip in the sample holds it."""
    with zipfile.ZipFile(SAMPLE / ZIP) as archive:
        return archive.read(name)


def _end_of_day(*day: int, cet: bool) -> datetime:
    """The end of a day in Frankfurt, in UTC: 23:59:59.999999 CET (UTC+1) or CEST (UTC+2)."""
    return datetime(*day, 22 if cet else 21, 59, 59, 999999, tzinfo=UTC)


def test_each_round_opens_at_the_end_of_its_results_day_in_frankfurt() -> None:
    run = _run(SAMPLE, "2024Q3", "2025Q1")
    records = _by_key(run)
    # The calendar's results days: 19/07/2024 and 18/10/2024 in summer time, 31/01/2025 in winter.
    assert records["2024Q3:HICP:2025"].available_at == _end_of_day(2024, 7, 19, cet=False)
    assert records["2024Q4:HICP:2025"].available_at == _end_of_day(2024, 10, 18, cet=False)
    winter = records["2025Q1:HICP:2025"]
    assert winter.available_at == _end_of_day(2025, 1, 31, cet=True)
    assert winter.availability.reference == f"{FILES}{DATES}#round=2025Q1;results_published=2025-01-31"
    assert (winter.availability.precision, winter.availability.source_local_zone) == ("day", "Europe/Berlin")
    assert (len(records), run.gaps) == (72, ())
    assert run.manifest.complete_coverage_frontier == _end_of_day(2025, 1, 31, cet=True)
    # Each round is its own forecast of 2025, not a version of the last one.
    assert {records[f"{name}:HICP:2025"].record_id for name in ("2024Q3", "2024Q4", "2025Q1")} == {
        "ecb-spf:2024Q3:HICP:2025", "ecb-spf:2024Q4:HICP:2025", "ecb-spf:2025Q1:HICP:2025"}


# The ECB's own averages of the same replies (SDMX dataset SPF, series
# Q.U2.<topic>.<bin or POINT>.<target>.Q.AVG and .NUM, read 2026-11-13): the mean point, the
# forecasters with a point, one bin's mean probability and the forecasters with a distribution.
ECB_AVERAGES = {
    ("2024Q3", "HICP", "2025"): (2.022816391071428, 56, "F2_0T2_4", 31.760544524680853, 47),
    ("2024Q4", "HICP", "2025"): (1.94552433, 56, "F1_8T2_2", 36.73917470456522, 46),
    ("2018Q1", "UNEM", "2018"): (8.368373229784613, 52, "F8_5T8_9", 29.21985094529149, 47),
    # Forecaster 52 gave no point and zero in every bin: no distribution, as the ECB counts it.
    ("2018Q1", "HICP", "2020"): (1.7826563894627907, 43, "F1_5T1_9", 37.20531303271026, 39),
}


@pytest.mark.parametrize(("key", "ecb"), ECB_AVERAGES.items(), ids=["-".join(key) for key in ECB_AVERAGES])
def test_the_consensus_is_the_ecbs_own_average(key: tuple[str, str, str],
                                               ecb: tuple[float, int, str, float, int]) -> None:
    round_name, topic, target = key
    # The fold itself, on today's real replies: the sample's Archive listing does not cover 2018,
    # so a run would make 2018Q1 a Gap (when a value opened is tested with the copies below).
    replies = parse_round(_member(f"{round_name}.csv").decode("utf-8-sig"), round_name)
    payload = consensus_payload(round_name, topic, target, replies[(topic, target)], date(2000, 1, 1))
    mean, n_point, code, probability, n_distribution = ecb
    assert (payload["mean_point"], payload["n_point"]) == (pytest.approx(mean, abs=1e-9), n_point)
    buckets = {bucket["source_range"]: bucket["probability_percent"] for bucket in payload["buckets"]}
    assert (buckets[code], payload["n_distribution"]) == (pytest.approx(probability, abs=1e-9), n_distribution)
    # The quartiles of the points are numpy's default percentiles of the same replies.
    points = replies[(topic, target)].points
    assert (payload["p25_point"], payload["p75_point"]) == (
        pytest.approx(numpy.percentile(points, 25)), pytest.approx(numpy.percentile(points, 75)))


def test_each_round_keeps_its_own_bins_and_horizons() -> None:
    records = _by_key(_run(SAMPLE, "2024Q3", "2024Q4"))
    old = [(b["source_range"], b["range"]) for b in records["2024Q3:HICP:2025"].payload["buckets"]]
    new = [(b["source_range"], b["range"]) for b in records["2024Q4:HICP:2025"].payload["buckets"]]
    # The ECB made the inflation bins half a point narrower in 2024Q4; nothing is remapped.
    assert (len(old), old[0], old[-1]) == (14, ("TN1_0", "below -1.0"), ("F5_0", "5.0 or above"))
    assert (len(new), new[0], new[1], new[-1]) == (
        13, ("TN0_8", "-0.8 or below"), ("FN0_7TN0_3", "-0.7 to -0.3"), ("F4_8", "4.8 or above"))
    horizons = {key.split(":")[2]: record.payload["horizon"] for key, record in records.items()
                if key.startswith("2024Q3:HICP:")}
    assert horizons == {"2024": "calendar year", "2025": "calendar year", "2025Jun": "rolling",
                        "2026": "calendar year", "2026Jun": "rolling", "2029": "longer term"}


def test_rounds_after_2026Q3_come_from_the_by_round_zip() -> None:
    """SPF_individual_forecasts.zip stopped growing after 2026Q3; 2026Q4 (published 30/10/2026,
    after the clock change) is in the by-round zip only."""
    run = _run(SAMPLE, "2026Q4", "2026Q4")
    record = _by_key(run)["2026Q4:HICP:2027"]
    assert (len(run.records), run.gaps) == (24, ())
    assert record.available_at == _end_of_day(2026, 10, 30, cet=True)
    assert (record.payload["mean_point"], record.payload["n_point"]) == (pytest.approx(2.633975002156863), 51)
    assert record.provenance["url"] == FILES + ZIP


def _digest(body: bytes) -> str:
    return base64.b32encode(hashlib.sha1(body).digest()).decode()


def _with_copies(raw_root: Path, copies: list[tuple[str, dict[str, str], str]],
                 unserved: tuple[str, ...] = (), listed: tuple[str, str] = ("20170101", "20261114"),
                 fetched: datetime = datetime(2026, 11, 14, tzinfo=UTC)) -> dict[str, Any]:
    """The sample, Archive copies of the zip as ``capture_copy`` saves them (each a zip of these
    members, and its saved headers with the origin's Last-Modified), and the Archive's listing of
    them plus of ``unserved`` captures nobody could fetch, over the days ``listed``, fetched at
    ``fetched`` (by default from before 2017Q1's results day to after the sample's capture of
    today's zip). Returns the selection's listing and copies, as acquire.py writes them."""
    write_sample(raw_root)
    rows, names = [], []
    for stamp, members, last_modified in copies:
        name, url = f"wayback/{stamp}/SPF_individual_forecasts.zip", f"https://web.archive.org/web/{stamp}id_/{ARCHIVED}"
        body = _zip(members)
        record_capture(raw_root, name, url, body, captured_at=CAPTURED, content_type="application/zip")
        headers = {"content-type": "application/zip", "x-archive-orig-last-modified": last_modified}
        record_capture(raw_root, f"{name}.headers.json", url, json.dumps(headers).encode(),
                       captured_at=CAPTURED, content_type="application/json")
        rows.append([stamp, ARCHIVED, _digest(body), "200", str(len(body))])
        names.append(name)
    rows += [[stamp, ARCHIVED, _digest(stamp.encode()), "200", "1"] for stamp in unserved]
    rows = [LISTING_FIELDS, *sorted(rows)]
    request = httpx.URL(CDX, params={"url": ARCHIVED, "output": "json", "from": listed[0], "to": listed[1],
                                     "matchType": "exact", "fl": ",".join(LISTING_FIELDS)})
    record_capture(raw_root, "wayback/cdx-test.json", str(request), json.dumps(rows).encode(),
                   captured_at=fetched, content_type="application/json")
    return {"listing": "wayback/cdx-test.json", "copies": names}


def _visible(run: AdapterRun, as_of: datetime) -> set[str]:
    """The Records a search at ``as_of`` can see (the store's rule: Available-at at or before it)."""
    return {record.logical_key for record in run.records if record.available_at <= as_of}


def test_2019Q2_keeps_the_months_its_forecasters_were_asked_about(tmp_path: Path) -> None:
    """2019Q2 is read from the zip as published: today's zip relabels its rolling targets one
    month later, which would mix them into other rounds' target_period."""
    selection = _with_copies(tmp_path, [("20190615180611", {"2019Q2.csv": FIRST_PRINT_2019Q2}, AS_PUBLISHED)])
    run = _run(tmp_path, "2019Q1", "2019Q3", **selection)
    records = _by_key(run)
    assert {key for key in records if key.startswith("2019Q2:")} == {"2019Q2:HICP:2020Feb",
                                                                      "2019Q2:UNEM:2020Jan"}
    hicp = records["2019Q2:HICP:2020Feb"]
    assert hicp.available_at == _end_of_day(2019, 4, 11, cet=False)
    assert (hicp.payload["n_point"], hicp.payload["mean_point"]) == (3, pytest.approx(4.6 / 3))
    assert hicp.provenance["url"] == COPY_URL
    # The rounds around it come from today's zip.
    assert records["2019Q1:HICP:2019Dec"].provenance["url"] == FILES + ZIP
    assert "2019Q3:HICP:2020Jun" in records and not run.gaps
    # Without a copy of the zip as published 2019Q2 is a Gap, never today's labels.
    run = _run(tmp_path / "none", "2019Q1", "2019Q3", **_with_copies(tmp_path / "none", []))
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("SPF_individual_forecasts.zip:2019Q2.csv", "first_print_not_captured")]
    assert not [key for key in _by_key(run) if key.startswith("2019Q2:")]
    assert run.manifest.complete_coverage_frontier == _end_of_day(2019, 1, 25, cet=True)


def test_a_copy_of_an_edition_after_the_results_day_is_no_first_print(tmp_path: Path) -> None:
    """A copy counts as the zip as published only if the origin had not changed the file since the
    round's results day: the copy of 2021-01-28 already carries the relabel. With the copy of
    2019-06-15 unserved, it is the earliest copy holding 2019Q2, and 2019Q2 is a Gap."""
    selection = _with_copies(tmp_path, [("20210128232759", {"2019Q2.csv": RELABELLED_2019Q2}, RELABELLED)],
                             unserved=("20190615180611",))
    run = _run(tmp_path, "2019Q2", "2019Q2", **selection)
    assert ([(gap.locator, gap.reason) for gap in run.gaps], run.records) == (
        [("wayback/20210128232759/SPF_individual_forecasts.zip", "first_print_unproven")], ())


def _edition_2019_01(today: str) -> str:
    """2018Q1.csv as the zip of 2019-01-24 prints it, from today's real member and the real line
    that differs: the core HICP section has its title and no replies, and forecaster 39's HICP
    2018 reply has its earlier distribution (the edition differs from today's in more of 39's
    replies, and in ways no Record sees: zeros for blanks, the assumptions' column order)."""
    head, core = today.split("CORE INFLATION EXPECTATIONS", 1)
    title, rest = core.split("\r\n", 1)
    assert REPLY_39_TODAY in head
    return (head.replace(REPLY_39_TODAY, REPLY_39_2019_01) + "CORE INFLATION EXPECTATIONS" + title
            + "\r\n" + rest[rest.index("GROWTH EXPECTATIONS"):])


def test_a_record_the_zip_gained_or_changed_later_opens_when_a_copy_first_shows_it(tmp_path: Path) -> None:
    """The earliest copy holding 2018Q1 (2019-03-16) has no core HICP replies and another HICP 2018
    distribution from forecaster 39. Those Records open when the copy of 2019-06-15 first shows
    today's values, and are not visible a microsecond before; the others open on the results day."""
    today = _member("2018Q1.csv").decode("utf-8-sig")
    # A later copy the comparison never needs is not read: one it could not read fails nothing.
    selection = _with_copies(tmp_path, [("20190316140537", {"2018Q1.csv": _edition_2019_01(today)}, EDITION_2019_01),
                                        ("20190615180611", {"2018Q1.csv": today}, EDITION_2019_04),
                                        ("20210128232759", {"2018Q1.csv": "WAGE EXPECTATIONS\r\n"}, RELABELLED)])
    run = _run(tmp_path, "2018Q1", "2018Q1", **selection)
    records = _by_key(run)
    later = {key for key, record in records.items() if record.available_at == SHOWN_2019_06_15}
    assert later == {f"2018Q1:CORE:{target}" for target in ("2018", "2018Dec", "2019", "2019Dec", "2020", "2022")} | {
        "2018Q1:HICP:2018"}
    assert records["2018Q1:HICP:2018"].availability == AvailabilityEvidence("exact", "exact_payload_capture", COPY_URL)
    assert {"2018Q1:CORE:2018", "2018Q1:HICP:2018"} <= _visible(run, SHOWN_2019_06_15)
    assert not {"2018Q1:CORE:2018", "2018Q1:HICP:2018"} & _visible(run, SHOWN_2019_06_15 - timedelta(microseconds=1))
    # The earlier values of HICP 2018 are not served: one Record, with today's values.
    today_hicp = parse_round(today, "2018Q1")[("HICP", "2018")]
    assert records["2018Q1:HICP:2018"].payload == consensus_payload("2018Q1", "HICP", "2018", today_hicp, date(2018, 1, 26))
    unchanged = records["2018Q1:RGDP:2018"]
    assert unchanged.available_at == _end_of_day(2018, 1, 26, cet=True)
    assert (len(records), len(later), run.gaps) == (24, 7, ())


def test_a_missing_copy_or_one_without_todays_values_is_a_gap(tmp_path: Path) -> None:
    """Never today's values on the results day without the comparison: when the Archive listed a
    copy taken after the results day and before the earliest copy we hold, the round is a Gap;
    when no copy shows a changed Record's values, that Record is."""
    today = _member("2018Q1.csv").decode("utf-8-sig")
    selection = _with_copies(tmp_path, [("20190615180611", {"2018Q1.csv": today}, EDITION_2019_04)],
                             unserved=("20190316140537",))
    run = _run(tmp_path, "2018Q1", "2018Q1", **selection)
    assert ([(gap.locator, gap.reason) for gap in run.gaps], run.records) == (
        [(f"https://web.archive.org/web/20190316140537id_/{ARCHIVED}", "archive_copy_missing")], ())
    selection = _with_copies(tmp_path / "only-2019-01", [
        ("20190316140537", {"2018Q1.csv": _edition_2019_01(today)}, EDITION_2019_01)])
    run = _run(tmp_path / "only-2019-01", "2018Q1", "2018Q1", **selection)
    assert sorted(gap.locator.split("#")[1] for gap in run.gaps if gap.reason == "changed_after_results_day") == sorted(
        [f"CORE:{target}" for target in ("2018", "2018Dec", "2019", "2019Dec", "2020", "2022")] + ["HICP:2018"])
    assert len(run.records) == 17
    # A copy the earliest holder's comparison needs that cannot be read fails the round, under its
    # own name; a named copy that cannot be loaded is a Gap of its own.
    selection = _with_copies(tmp_path / "broken", [("20190316140537", {"2018Q1.csv": "WAGE EXPECTATIONS\r\n"},
                                                    EDITION_2019_01)])
    run = _run(tmp_path / "broken", "2018Q1", "2018Q1", **{**selection, "copies": [
        *selection["copies"], "wayback/20190615180611/SPF_individual_forecasts.zip"]})
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("wayback/20190615180611/SPF_individual_forecasts.zip", "capture_unavailable:FileNotFoundError"),
        ("wayback/20190316140537/SPF_individual_forecasts.zip:2018Q1.csv",
         "unrecognised_round:unknown section 'WAGE EXPECTATIONS'")]


def test_rounds_the_archive_listing_does_not_cover_are_gaps(tmp_path: Path) -> None:
    """The comparison sees only what the listing covers. The sample's listing runs from 2024-07-01:
    with it 2018Q1, whose core HICP replies the zip gained in 2019, would open every Record on its
    results day, so it is a Gap; so is a round whose listing ends before our capture of today's
    zip (2026-11-13), since a copy after it could show a change."""
    run = _run(SAMPLE, "2018Q1", "2018Q1")
    assert ([(gap.locator, gap.reason) for gap in run.gaps], run.records) == (
        [(SAMPLE_SELECTION["listing"], "archive_listing_does_not_cover")], ())
    assert {key.split(":")[0] for key in _by_key(_run(SAMPLE, "2024Q3", "2024Q4"))} == {"2024Q3", "2024Q4"}
    selection = _with_copies(tmp_path, [], listed=("20170101", "20261112"))
    run = _run(tmp_path, "2024Q3", "2024Q3", **selection)
    assert ([(gap.locator, gap.reason) for gap in run.gaps], run.records) == (
        [("wayback/cdx-test.json", "archive_listing_does_not_cover")], ())
    # A listing covers no later than when it was fetched, whatever day it asked up to.
    selection = _with_copies(tmp_path / "2020", [], listed=("20170101", "20991231"),
                             fetched=datetime(2020, 6, 1, tzinfo=UTC))
    run = _run(tmp_path / "2020", "2019Q1", "2019Q1", **selection)
    assert ([(gap.locator, gap.reason) for gap in run.gaps], run.records) == (
        [("wayback/cdx-test.json", "archive_listing_does_not_cover")], ())


@pytest.mark.parametrize("refused", [False, True], ids=["served", "first-print-refused"])
def test_acquire_names_every_copy_the_archive_serves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: object, refused: bool,
) -> None:
    """acquire lists the Archive's captures from the first selected round's quarter on and captures
    each distinct copy, naming those served whole in the selection. When the Archive refuses the
    copy of 2019-06-15, the earliest copy holding 2019Q2 is of 2021-01-28, which relabels it: the
    Adapter gives 2019Q2 a Gap. The ECB and the Archive are MockTransports serving the sample's
    files and small zips."""
    copies = [("20190316140537", _zip({"2019Q1.csv": _member("2019Q1.csv")}), EDITION_2019_01),
              ("20190615180611", _zip({"2019Q1.csv": _member("2019Q1.csv"), "2019Q2.csv": FIRST_PRINT_2019Q2}),
               AS_PUBLISHED),
              ("20210128232759", _zip({"2019Q1.csv": _member("2019Q1.csv"), "2019Q2.csv": RELABELLED_2019Q2}),
               RELABELLED)]
    listing = [LISTING_FIELDS, *([stamp, ARCHIVED, _digest(body), "200", str(len(body))]
                                 for stamp, body, _ in copies)]
    served = {f"https://web.archive.org/web/{stamp}id_/{ARCHIVED}": (body, edited)
              for stamp, body, edited in copies}
    ecb = {FILES + ZIP: (SAMPLE / ZIP).read_bytes(), FILES + DATES: (SAMPLE / DATES).read_bytes()}
    sent: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        sent.append(url)
        if url.startswith(CDX):
            return httpx.Response(200, json=listing)
        if url in ecb:
            return httpx.Response(200, content=ecb[url])
        if refused and "20190615180611" in url:
            return httpx.Response(404)
        body, edited = served[url]
        # Streamed, as the network sends it: capture_copy keeps the raw bytes (iter_raw).
        return httpx.Response(200, content=iter([body]), headers={"x-archive-orig-last-modified": edited})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **options: client(transport=httpx.MockTransport(answer), **options))
    chosen = acquire(tmp_path, {"start_round": "2019Q1", "end_round": "2019Q3"})
    assert "from=20190101" in next(url for url in sent if url.startswith(CDX))
    kept = ["20190316140537", "20210128232759"] if refused else ["20190316140537", "20190615180611", "20210128232759"]
    assert chosen["copies"] == [f"wayback/{stamp}/SPF_individual_forecasts.zip" for stamp in kept]
    run = EcbSpfAdapter(tmp_path, chosen).run(run_id="t")
    q2 = {key for key in _by_key(run) if key.startswith("2019Q2:")}
    if not refused:
        assert q2 == {"2019Q2:HICP:2020Feb", "2019Q2:UNEM:2020Jan"} and not run.gaps
        return
    assert (q2, [gap.reason for gap in run.gaps]) == (set(), ["first_print_unproven"])


def _with_zip(raw_root: Path, members: dict[str, bytes | str]) -> None:
    """The sample's calendar and listing, with a zip of these members in place of today's zip."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True, ignore=shutil.ignore_patterns(f"{ZIP}*"))
    record_capture(raw_root, ZIP, FILES + ZIP, _zip(members), captured_at=CAPTURED,
                   content_type="application/zip")


def test_a_round_the_zip_lacks_or_cannot_be_read_is_a_gap(tmp_path: Path) -> None:
    """A round with a section title or a bin code the Adapter does not know fails closed as a
    whole (an unknown bin code once stopped the whole run); a round not in the zip, or whose CSV
    holds no forecasts (only the assumptions section), is a Gap."""
    assumptions_only = _member("2025Q2.csv")[_member("2025Q2.csv").index(b"ASSUMPTIONS"):]
    _with_zip(tmp_path, {"2024Q3.csv": _member("2024Q3.csv").replace(b"ASSUMPTIONS", b"WAGE EXPECTATIONS"),
                         "2025Q1.csv": _member("2025Q1.csv").replace(b",F4_8", b",G4_8"),
                         "2025Q2.csv": assumptions_only, "2025Q3.csv": _member("2025Q3.csv")})
    run = _run(tmp_path, "2024Q3", "2025Q3")
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        (f"{ZIP}:2024Q3.csv", "unrecognised_round:unknown section 'WAGE EXPECTATIONS'"),
        (f"{ZIP}:2024Q4.csv", "round_csv_missing"),
        (f"{ZIP}:2025Q1.csv", "unrecognised_round:bin code 'G4_8'"),
        (f"{ZIP}:2025Q2.csv", "unrecognised_round:no forecasts")]
    assert {key.split(":")[0] for key in _by_key(run)} == {"2025Q3"}
    assert run.manifest.complete_coverage_frontier is None


def test_a_missing_calendar_or_a_round_it_does_not_date_is_a_gap(tmp_path: Path) -> None:
    shutil.copytree(SAMPLE, tmp_path, dirs_exist_ok=True, ignore=shutil.ignore_patterns(f"{DATES}*"))
    run = _run(tmp_path, "2024Q3", "2024Q4")
    assert ([gap.reason for gap in run.gaps], run.records) == (["capture_unavailable:FileNotFoundError"], ())
    # The calendar dates rounds up to 2026Q4.
    run = _run(SAMPLE, "2026Q4", "2027Q1")
    assert [(gap.locator, gap.reason, gap.vintage_range) for gap in run.gaps] == [
        (DATES, "no_results_day_in_calendar", ("2027Q1", "2027Q1"))]
    assert len(run.records) == 24


def test_rounds_before_2017Q1_are_refused(tmp_path: Path) -> None:
    """Nobody checked them: the ECB offered the replies for download only from 2010, and today's
    zip holds 2016Q4 replies added after mid-2019 (core HICP 2017: 30 forecasters, 29 in 2019)."""
    with pytest.raises(ValueError, match="from 2017Q1"):
        EcbSpfAdapter(SAMPLE, {"start_round": "2016Q4", "end_round": "2017Q1"})
    with pytest.raises(ValueError, match="from 2017Q1"):
        acquire(tmp_path, {"start_round": "2005Q1", "end_round": "2005Q1"})
