"""Eurostat GDP vintages (ei_na_q_vtg): Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eurostat_gdp.adapter import EurostatGdpAdapter
from worldreset.adapters.eurostat_gdp.feed import gdp_estimate
from worldreset.core.models import Record

CAPTURED = datetime(2026, 11, 11, 0, 0, tzinfo=UTC)
API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/ei_na_q_vtg?format=JSON"
FEED = "https://ec.europa.eu/eurostat/news/euro-indicators?p_p_resource_id=atom&pageNumber=1"
QUARTERS = ["2024-Q1", "2024-Q2", "2024-Q3", "2024-Q4", "2025-Q1"]
# Two vintages: 2025-09-05, the t+65 release of 2025-Q2, and 2025-10-20, a database update
# that revised every quarter (the real values, euro area, seasonally and calendar adjusted).
LEVELS = {
    "2025-10-20": [2611432.0, 2617315.5, 2627925.7, 2639176.3, 2654058.4],
    "2025-09-05": [2609480.4, 2614722.6, 2625349.2, 2635852.4, 2650632.3],
    "2025-07-30": [2609480.4, 2614722.6, 2625349.2, 2635852.4, 2650632.3],   # unchanged: no Record
}
FEED_BODY = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Eurostat - Custom RSS Feed</title>
  <entry>
    <title>Government debt at 88.2% of GDP in euro area</title>
    <link rel="alternate" href="https://ec.europa.eu/eurostat/product?code=2-21102025-ap" />
    <published>2025-10-21T09:00:00Z</published>
    <summary type="html">At the end of the second quarter of 2025 ...</summary>
  </entry>
  <entry>
    <title>GDP and employment both up by 0.1% in the euro area</title>
    <link rel="alternate" href="https://ec.europa.eu/eurostat/product?code=2-05092025-ap" />
    <published>2025-09-05T09:00:00Z</published>
    <summary type="html">In the second quarter of 2025 ...</summary>
  </entry>
  <entry>
    <title>GDP up by 0.1% in the euro area and by 0.2% in the EU</title>
    <link rel="alternate" href="https://ec.europa.eu/eurostat/product?code=2-30072025-ap" />
    <published>2025-07-30T09:00:00Z</published>
    <summary type="html">In the second quarter of 2025 ...</summary>
  </entry>
</feed>
"""


def _jsonstat(levels: dict[str, list[float]]) -> bytes:
    revdates = list(levels)
    values = {str(r * len(QUARTERS) + q): level for r, revdate in enumerate(revdates)
              for q, level in enumerate(levels[revdate])}
    dimension = {name: {"category": {"index": {code: i for i, code in enumerate(codes)}}}
                 for name, codes in [("freq", ["Q"]), ("revdate", revdates), ("s_adj", ["SCA"]),
                                     ("unit", ["CLV05_MEUR"]), ("geo", ["EA"]), ("time", QUARTERS)]}
    return json.dumps({"id": ["freq", "revdate", "s_adj", "unit", "geo", "time"],
                       "size": [1, len(revdates), 1, 1, 1, len(QUARTERS)],
                       "dimension": dimension, "value": values}).encode()


def write_sample(raw_root: Path, levels: dict[str, list[float]] | None = None) -> dict[str, Any]:
    record_capture(raw_root, "ei_na_q_vtg.json", API, _jsonstat(levels or LEVELS),
                   captured_at=CAPTURED, content_type="application/json")
    record_capture(raw_root, "feed/page-1.xml", FEED, FEED_BODY.encode(), captured_at=CAPTURED,
                   content_type="application/atom+xml")
    return {"geos": ["EA"], "s_adj": ["SCA"], "quarters": {"from": "2025-Q1", "to": "2025-Q1"},
            "revdates": None, "feed_pages": [1]}


def test_a_revision_opens_at_its_own_revdate(tmp_path: Path) -> None:
    run = EurostatGdpAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = {record.vintage_key: record for record in run.records}
    # 2025-07-30 first prints 2025-Q1; 2025-09-05 repeats it (no Record); 2025-10-20 revises it.
    assert sorted(records) == ["2025-07-30", "2025-10-20"]
    first, revised = records["2025-07-30"], records["2025-10-20"]
    # A GDP release day opens at 11:00 Luxembourg (CEST: 09:00 UTC).
    assert first.available_at == datetime(2025, 7, 30, 9, 0, tzinfo=UTC)
    assert first.payload["revdate_kind"] == "gdp_release" and first.payload["estimate"] == "t+30"
    assert first.payload["release_code"] == "2-30072025-ap"
    assert first.payload["change"] == "first_print"
    # A database update with no release opens at the end of its day in Luxembourg.
    assert revised.available_at == datetime(2025, 10, 20, 21, 59, 59, 999999, tzinfo=UTC)
    assert revised.payload["revdate_kind"] == "database_update" and revised.payload["estimate"] is None
    assert revised.payload["change"] == "revision" and revised.payload["value"] == 2654058.4
    assert first.logical_key == revised.logical_key == "EA:SCA:CLV05_MEUR:B1GQ:2025:Q1"
    # Growth inside each vintage: q/q against 2024-Q4 and y/y against 2024-Q1 of the same vintage.
    assert (first.payload["growth_qoq_pct"], first.payload["growth_yoy_pct"]) == (0.6, 1.6)
    assert (revised.payload["growth_qoq_pct"], revised.payload["growth_yoy_pct"]) == (0.6, 1.6)
    assert not run.gaps


def test_a_changed_base_quarter_is_a_new_version_of_the_growth(tmp_path: Path) -> None:
    levels = dict(LEVELS)
    levels["2025-09-05"] = [2609480.4, 2614722.6, 2625349.2, 2630000.0, 2650632.3]
    run = EurostatGdpAdapter(tmp_path, write_sample(tmp_path, levels)).run(run_id="test")
    versions = {record.vintage_key: record.payload for record in run.records}
    assert sorted(versions) == ["2025-07-30", "2025-09-05", "2025-10-20"]
    assert versions["2025-09-05"]["value"] == versions["2025-07-30"]["value"]
    assert versions["2025-09-05"]["growth_qoq_pct"] == 0.8


def test_estimates_follow_the_days_since_the_quarter_end() -> None:
    assert gdp_estimate("GDP up by 0.1% in both the euro area and the EU", date(2026, 4, 30)) == "t+30"
    assert gdp_estimate("GDP and employment both up by 0.1%", date(2026, 5, 13)) == "t+45"
    assert gdp_estimate("GDP down by 0.2% and employment up", date(2026, 6, 5)) == "t+65"
    assert gdp_estimate("Government debt at 87.8% of GDP in euro area", date(2026, 4, 22)) is None


def test_a_missing_vintage_file_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path / "raw")
    run = EurostatGdpAdapter(tmp_path / "absent", selection).run(run_id="t")
    assert [gap.reason for gap in run.gaps] == ["feed_unavailable:FileNotFoundError",
                                                "capture_unavailable:FileNotFoundError"]
    assert not run.records


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: a first print and a revision."""
    return list(EurostatGdpAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
