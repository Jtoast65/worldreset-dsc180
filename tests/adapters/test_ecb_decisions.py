"""ECB monetary policy decisions: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.ecb_decisions.adapter import EcbDecisionsAdapter, key_rates
from worldreset.core.models import Record

CAPTURED = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
FILLER = " The Governing Council will continue to monitor developments closely." * 4


def _page(title: str, day: str, body: str) -> bytes:
    return (f"<html><body><main><h1>PRESS RELEASE</h1><h2>{title}</h2><p>{day}</p>"
            f"<p>{body}{FILLER}</p><p>CONTACT European Central Bank Directorate General "
            f"Communications</p></main><footer>SEE ALSO</footer></body></html>").encode()


UNCHANGED_2022 = ("The Governing Council decided that the interest rate on the main refinancing "
                  "operations and the interest rates on the marginal lending facility and the "
                  "deposit facility will remain unchanged at 0.00%, 0.25% and -0.50% respectively. "
                  "The Governing Council intends to raise the key ECB interest rates by 25 basis "
                  "points at its July monetary policy meeting.")
HIKE_2022 = ("The Governing Council decided to raise the three key ECB interest rates by 50 basis "
             "points. Accordingly, the interest rate on the main refinancing operations and the "
             "interest rates on the marginal lending facility and the deposit facility will be "
             "increased to 0.50%, 0.75% and 0.00% respectively, with effect from 27 July 2022.")
# 2024-09-12: the DFR in one sentence, MRO and MLF in a second "respectively" sentence.
CUT_2024 = ("The Governing Council today decided to lower the deposit facility rate by 25 basis "
            "points. Accordingly, the deposit facility rate will be decreased to 3.50%. The "
            "interest rates on the main refinancing operations and the marginal lending facility "
            "will be decreased to 3.65% and 3.90% respectively. The spread between the interest "
            "rate on the main refinancing operations and the deposit facility rate will be set at "
            "15 basis points. The changes will take effect from 18 September 2024.")
PEPP = ("The Governing Council decided to launch a new temporary asset purchase programme of "
        "private and public sector securities, the Pandemic Emergency Purchase Programme (PEPP), "
        "with an overall envelope of EUR 750 billion.")
COLLATERAL = "The Governing Council adopted a package of temporary collateral easing measures."

# (path, pub_timestamp, type, title, body)
RELEASES = [
    ("/press/pr/date/2020/html/ecb.pr200318_1~3949d6f266.en.html", 1584571500, 92,
     "ECB announces EUR 750 billion Pandemic Emergency Purchase Programme (PEPP)", PEPP),
    ("/press/pr/date/2020/html/ecb.pr200407~2472a8ccda.en.html", 1586260800, 92,
     "ECB announces package of temporary collateral easing measures", COLLATERAL),
    ("/press/pr/date/2022/html/ecb.mp220609~122666c272.en.html", 1654775100, 92,
     "Monetary policy decisions", UNCHANGED_2022),
    ("/press/pr/date/2022/html/ecb.pr220615~2aa3900e0a.en.html", 1655295000, 1,
     "Statement after the ad hoc meeting of the ECB Governing Council",
     "The Governing Council held an ad hoc meeting to discuss current market conditions."),
    ("/press/pr/date/2022/html/ecb.mp220721~53e5bdd317.en.html", 1658405700, 92,
     "Monetary policy decisions", HIKE_2022),
    ("/press/pr/date/2024/html/ecb.mp240912~67cb23badb.en.html", 1726143300, 92,
     "Monetary policy decisions", CUT_2024),
]


def write_sample(raw_root: Path, skip: str | None = None) -> dict[str, Any]:
    """Synthetic pages for a PEPP release, a collateral release (no Record), the last 13:45
    decision, the 2022 ad hoc statement (type 1), the first 14:15 decision and 2024-09-12."""
    releases = []
    for path, stamp, kind, title, body in RELEASES:
        filename = "pages/" + Path(path).name
        # Only pages the Adapter reads are captured (acquire.py does the same).
        if filename != skip and body is not COLLATERAL:
            record_capture(raw_root, filename, "https://www.ecb.europa.eu" + path,
                           _page(title, "", body), captured_at=CAPTURED, content_type="text/html")
        releases.append({"id": stamp % 100000, "pub_timestamp": stamp, "type": kind,
                         "title": title, "path": path, "filename": filename})
    return {"start_day": "2020-03-01", "end_day": "2024-09-30", "releases": releases}


def _by_key(run: Any) -> dict[str, Record]:
    return {record.logical_key: record for record in run.records}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = EcbDecisionsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run)
    # 13:45 Frankfurt up to 2022-06-09 (11:45 UTC in summer), 14:15 from 2022-07-21.
    assert records["mp220609"].available_at == datetime(2022, 6, 9, 11, 45, tzinfo=UTC)
    assert records["mp220609:key_rates"].available_at == datetime(2022, 6, 9, 11, 45, tzinfo=UTC)
    assert records["mp220721"].available_at == datetime(2022, 7, 21, 12, 15, tzinfo=UTC)
    assert records["mp240912:key_rates"].available_at == datetime(2024, 9, 12, 12, 15, tzinfo=UTC)
    # Document-only releases open at their own pub_timestamp: 23:45 CET, 14:10 CEST.
    assert records["pr200318_1"].available_at == datetime(2020, 3, 18, 22, 45, tzinfo=UTC)
    assert records["pr200318_1"].payload["scheduled"] is False
    assert records["pr220615"].available_at == datetime(2022, 6, 15, 12, 10, tzinfo=UTC)
    assert records["pr220615"].payload["scheduled"] is False
    assert "pr220615:key_rates" not in records and "pr200318_1:key_rates" not in records
    # The collateral release is listed under type 92 but is not a decision: no Record.
    assert "pr200407" not in records
    assert [gap.reason for gap in run.gaps] == ["not_a_decision_release"]
    assert len(run.records) == 5 + 3


def test_key_rates_rows_as_printed(tmp_path: Path) -> None:
    records = _by_key(EcbDecisionsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="t"))
    rows = {key: {k: records[key].payload[k] for k in ("mro", "mlf", "dfr", "change_bp",
                                                       "effective_date")}
            for key in ("mp220609:key_rates", "mp220721:key_rates", "mp240912:key_rates")}
    assert rows == {
        # Guidance for the July meeting ("intends to raise ... by 25") is not this decision.
        "mp220609:key_rates": {"mro": "0.00", "mlf": "0.25", "dfr": "-0.50", "change_bp": 0,
                               "effective_date": None},
        "mp220721:key_rates": {"mro": "0.50", "mlf": "0.75", "dfr": "0.00", "change_bp": 50,
                               "effective_date": "2022-07-27"},
        "mp240912:key_rates": {"mro": "3.65", "mlf": "3.90", "dfr": "3.50", "change_bp": -25,
                               "effective_date": "2024-09-18"},
    }


def test_the_2019_respectively_wording() -> None:
    text = ("(1) The interest rate on the deposit facility will be decreased by 10 basis points to "
            "-0.50%. The interest rate on the main refinancing operations and the rate on the "
            "marginal lending facility will remain unchanged at their current levels of 0.00% and "
            "0.25% respectively.")
    assert key_rates(text) == {"dfr": "-0.50", "mro": "0.00", "mlf": "0.25", "change_bp": -10,
                               "effective_date": None}


def test_an_unrecognised_rate_sentence_fails_closed(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    broken = tmp_path / "other"
    for path, stamp, kind, title, body in RELEASES:
        if "mp240912" in path:
            body = body.replace("3.65% and 3.90% respectively", "3.65% respectively")
        record_capture(broken, "pages/" + Path(path).name, "https://www.ecb.europa.eu" + path,
                       _page(title, "", body), captured_at=CAPTURED)
    records = _by_key(EcbDecisionsAdapter(broken, selection).run(run_id="t"))
    run = EcbDecisionsAdapter(broken, selection).run(run_id="t")
    assert "mp240912" in records and "mp240912:key_rates" not in records
    assert any(gap.reason.startswith("key_rates_not_recognised") for gap in run.gaps)


def test_a_missing_page_is_a_gap(tmp_path: Path) -> None:
    missing = "pages/ecb.mp220721~53e5bdd317.en.html"
    run = EcbDecisionsAdapter(tmp_path, write_sample(tmp_path, skip=missing)).run(run_id="t")
    assert "mp220721" not in _by_key(run)
    assert ("pages/ecb.mp220721~53e5bdd317.en.html", "page_unavailable:FileNotFoundError") in [
        (gap.locator, gap.reason) for gap in run.gaps]


@pytest.mark.parametrize(("start", "end", "count"), [("2022-06-09", "2022-06-09", 2),
                                                     ("2022-06-10", "2022-07-20", 1)])
def test_the_selection_bounds_the_days(tmp_path: Path, start: str, end: str, count: int) -> None:
    selection = {**write_sample(tmp_path), "start_day": start, "end_day": end}
    assert len(EcbDecisionsAdapter(tmp_path, selection).run(run_id="t").records) == count


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: press releases and key-rate rows."""
    return list(EcbDecisionsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
