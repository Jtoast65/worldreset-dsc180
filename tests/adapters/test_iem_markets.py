"""Iowa Electronic Markets, from the real sample and pages made in its layout.

The sample (``samples/iem-markets``) holds, as served on 2026-12-02: PRES20_WTA's info page and
its November 2020 prices (the month of the election; no prospectus link), and Congress26's info
page, prospectus and November 2025 prices. No Wayback copies (the cloud host is refused by the
Archive).
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.iem_markets import title
from worldreset.adapters.iem_markets.adapter import IemMarketsAdapter
from worldreset.adapters.iem_markets.pages import BASE, prices
from worldreset.adapters.wayback import copy_url
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "iem-markets"
CONGRESS = "2026-u-s-congressional-control-winner-takes-all-market"


def write_sample(raw_root: Path) -> dict[str, Any]:
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return IemMarketsAdapter(raw_root, selection).run(run_id="test")


def sample_records(tmp_path: Path) -> list[Record]:
    return list(_run(tmp_path, write_sample(tmp_path)).records)


def _row(run: AdapterRun, key: str) -> Record:
    found = [r for r in run.records if r.logical_key == key]
    assert len(found) == 1, key
    return found[0]


def test_a_day_opens_at_the_end_of_its_trade_day_in_iowa_city(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    day = _row(run, "PRES20_WTA:DEM20_WTA:2020-11-03")
    assert day.available_at == datetime(2020, 11, 4, 5, 59, 59, 999999, tzinfo=UTC)    # CST
    assert (day.availability.precision, day.availability.basis) == ("day", "source_declared_time")
    assert day.payload["contract_terms"].startswith("$1 if the Democratic Party nominee")
    assert (title(day) or "").startswith("IEM PRES20_WTA DEM20_WTA 2020-11-03: last ")
    # The page ends on 11/04, the day after the election: 2 contracts x 4 days.
    assert len([r for r in run.records if r.payload["market"] == "PRES20_WTA"]) == 8
    assert _row(run, "Congress26:DH_RS26:2025-11-01").available_at == \
        datetime(2025, 11, 2, 4, 59, 59, 999999, tzinfo=UTC)                           # CDT


def test_zero_prices_are_null_and_no_trade_days_carried(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    quiet = _row(run, "Congress26:DH_RS26:2025-11-01")
    assert quiet.payload["units"] == 0 and quiet.payload["carried"] is True
    assert (quiet.payload["low"], quiet.payload["high"], quiet.payload["last"]) == (None, None, 0.48)
    assert quiet.payload["low_printed"] == "0.000"
    assert _row(run, "Congress26:DH_DS26:2025-11-01").payload["last"] is None
    traded = _row(run, "PRES20_WTA:DEM20_WTA:2020-11-01")
    assert (traded.payload["units"], traded.payload["dollar_volume"]) == (803, 720.329)
    assert traded.payload["carried"] is False


def test_the_prospectus_opens_at_the_first_copy_held(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    [doc] = [r for r in run.records if r.payload_kind == "prospectus"]
    assert doc.payload["market"] == "Congress26"
    assert doc.payload["title"].startswith("IEM Prospectus: 2026 U.S. Congressional Control")
    assert "RH_RS26" in doc.payload["text"]
    # Only today's page: it opens when we captured it.
    assert doc.available_at == datetime.fromisoformat(doc.provenance["acquired_at"])
    assert doc.availability.basis == "exact_payload_capture"
    assert [gap.reason for gap in run.gaps] == ["no_prospectus:PRES20_WTA"]


def test_a_wayback_copy_dates_the_prospectus(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    market = selection["markets"][1]
    stamp, name = "20250725140000", f"prospectus-{CONGRESS}.html"
    body = (tmp_path / market["prospectus"]).read_bytes()
    url = copy_url(stamp, f"{BASE}/iem_prospectus/x/")
    record_capture(tmp_path, f"wayback/{stamp}/{name}", url, body, final_url=url,
                   captured_at=datetime(2026, 12, 2, tzinfo=UTC), content_type="text/html")
    record_capture(tmp_path, f"wayback/{stamp}/{name}.headers.json", url, b"{}\n",
                   captured_at=datetime(2026, 12, 2, tzinfo=UTC))
    market["wayback"] = {"prospectus": {"listing": None, "copy": f"wayback/{stamp}/{name}"}}
    run = _run(tmp_path, selection)
    [doc] = [r for r in run.records if r.payload_kind == "prospectus"]
    assert doc.available_at == datetime(2025, 7, 25, 14, 0, tzinfo=UTC)
    assert doc.payload["copy"] == "wayback"


def test_rows_before_the_open_date_are_dropped(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    name = selection["markets"][0]["info"]
    # Move PRES20_WTA's Open Date to 2020-11-03.
    body = (tmp_path / name).read_text().replace("02/07/19 11:30:00", "11/03/20 11:30:00")
    (tmp_path / name).unlink()
    (tmp_path / f"{name}.capture.json").unlink()
    record_capture(tmp_path, name, f"{BASE}/iem_market_info/pres20_wta/", body.encode(),
                   captured_at=datetime(2026, 12, 2, tzinfo=UTC), content_type="text/html")
    run = _run(tmp_path, {**selection, "markets": [selection["markets"][0]]})
    days = sorted({r.payload["trade_day"] for r in run.records})
    assert days == ["2020-11-03", "2020-11-04"]


def test_missing_and_mismatched_pages_are_gaps(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    pres, congress = selection["markets"]
    (tmp_path / pres["prices"]["2020-11"]).unlink()
    pres["prices"]["2020-12"] = congress["prices"]["2025-11"]       # Congress26's page
    run = _run(tmp_path, selection)
    reasons = sorted(gap.reason for gap in run.gaps)
    assert reasons[0] == "no_prospectus:PRES20_WTA"
    assert any(r.startswith("price_page_unreadable:PRES20_WTA:2020-11") for r in reasons)
    assert "price_page_names_other_market:PRES20_WTA:2020-12:Congress26" in reasons


def test_rows_with_other_than_seven_cells_are_reported() -> None:
    page = ("<TABLE><tr><th>Date</th><th>Contract</th><th>Units</th><th>Dollar Volume</th>"
            "<th>Low Price</th><th>High Price</th><th>Last Price</th></tr>"
            "<tr><td>11/01/20<td>DEM20_WTA</td><td>1<td>0.5</td><td>0.5<td>0.5</td><td>0.5</tr>"
            "<tr><td>11/02/20<td>DEM20_WTA</td><td>1</tr></TABLE>")
    rows, bad = prices(page)
    assert [r.contract for r in rows] == ["DEM20_WTA"] and len(bad) == 1
