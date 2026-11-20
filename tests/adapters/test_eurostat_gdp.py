"""Eurostat GDP vintages (ei_na_q_vtg), on the real sample in samples/eurostat-gdp (euro area
2025-Q1 at a t+65 release REVDATE and a database-update REVDATE), plus small captures in the
API's and the feed's layouts for what the sample cannot show."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eurostat_gdp.adapter import EurostatGdpAdapter
from worldreset.core.models import Record

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "eurostat-gdp"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample, as acquire.py captured it."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((raw_root / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: the t+65 vintage and the revision after it."""
    return list(EurostatGdpAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def test_a_release_vintage_and_a_database_update_open_at_their_own_times(tmp_path: Path) -> None:
    run = EurostatGdpAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample")
    first, revised = sorted(run.records, key=lambda record: record.available_at)
    # 2025-09-05 is the t+65 release of 2025-Q2: 11:00 Luxembourg (CEST, 09:00 UTC).
    assert (first.vintage_key, first.available_at) == ("2025-09-05", datetime(2025, 9, 5, 9, 0, tzinfo=UTC))
    assert (first.payload["estimate"], first.payload["release_code"]) == ("t+65", "2-05092025-ap")
    # 2025-10-20 is a database update with no release: the end of that day in Luxembourg.
    assert (revised.vintage_key, revised.available_at) == \
        ("2025-10-20", datetime(2025, 10, 20, 21, 59, 59, 999999, tzinfo=UTC))
    assert (revised.payload["revdate_kind"], revised.payload["change"]) == ("database_update", "revision")
    assert (first.payload["value"], revised.payload["value"]) == (2650632.3, 2654058.4)
    # Growth inside each vintage, from its own levels: 0.6% q/q as the release printed.
    assert (first.payload["growth_qoq_pct"], first.payload["growth_yoy_pct"]) == (0.6, 1.6)
    assert not run.gaps


# Small captures in the real layouts ---------------------------------------------------------

CAPTURED = datetime(2026, 11, 13, tzinfo=UTC)
# The real feed entries of the 2020-Q2 preliminary flash and the 2018-Q4 preliminary flash.
FLASH_2020 = ("2-31072020-bp", ("Preliminary flash estimate for the second quarter of 2020: GDP down by "
                                "12.1% in the euro area and by 11.9% in the EU"), "2020-07-31T09:00:00Z")
FLASH_2019 = ("2-31012019-ap", "GDP up by 0.2% in the euro area and by 0.3% the EU28", "2019-01-31T10:00:00Z")


def _run(tmp_path: Path, entry: tuple[str, str, str], quarters: list[str],
         levels: dict[str, list[float]]):
    """A run over one feed entry and an ei_na_q_vtg answer for euro area SCA (one level per
    REVDATE and quarter), selecting the last quarter."""
    code, title, published = entry
    feed = ('<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
            f'<title>{title}</title><link rel="alternate" href="https://ec.europa.eu/eurostat/product?code={code}"/>'
            f"<published>{published}</published><summary>...</summary></entry></feed>")
    revdates = list(levels)
    dimension = {name: {"category": {"index": {code: i for i, code in enumerate(codes)}}}
                 for name, codes in [("freq", ["Q"]), ("revdate", revdates), ("s_adj", ["SCA"]),
                                     ("unit", ["CLV05_MEUR"]), ("geo", ["EA"]), ("time", quarters)]}
    answer = {"id": ["freq", "revdate", "s_adj", "unit", "geo", "time"],
              "size": [1, len(revdates), 1, 1, 1, len(quarters)], "dimension": dimension,
              "value": {str(r * len(quarters) + q): level for r, revdate in enumerate(revdates)
                        for q, level in enumerate(levels[revdate]) if level is not None}}
    record_capture(tmp_path, "feed/page-3.xml", "https://ec.europa.eu/eurostat/news/euro-indicators?page=3",
                   feed.encode(), captured_at=CAPTURED)
    record_capture(tmp_path, "ei_na_q_vtg.json", "https://ec.europa.eu/eurostat/api/ei_na_q_vtg",
                   json.dumps(answer).encode(), captured_at=CAPTURED)
    selection = {"geos": ["EA"], "s_adj": ["SCA"], "quarters": {"from": quarters[-1], "to": quarters[-1]},
                 "revdates": None, "feed_pages": [3]}
    return EurostatGdpAdapter(tmp_path, selection).run(run_id="t")


QUARTERS_2020 = ["2019-Q2", "2019-Q3", "2019-Q4", "2020-Q1", "2020-Q2"]
LEVELS_2020 = [2_900_000.0, 2_910_000.0, 2_910_000.0, 2_800_000.0, 2_461_000.0]


def test_the_2020_q2_preliminary_flash_opens_at_11_luxembourg(tmp_path: Path) -> None:
    """M4: its title starts "Preliminary flash estimate ...: GDP down by 12.1%", which the
    package's own "^GDP" rule did not take for a GDP release, so the vintage opened at the end
    of the day as a database update."""
    (record,) = _run(tmp_path, FLASH_2020, QUARTERS_2020, {"2020-07-31": LEVELS_2020}).records
    assert record.available_at == datetime(2020, 7, 31, 9, 0, tzinfo=UTC)
    assert (record.payload["revdate_kind"], record.payload["estimate"], record.payload["release_code"]) == \
        ("gdp_release", "t+30", "2-31072020-bp")
    assert record.payload["growth_qoq_pct"] == -12.1


def test_a_vintage_holding_an_unreleased_quarter_opens_with_its_release(tmp_path: Path) -> None:
    """The REVDATE 2019-01-11 already holds 2018-Q4 (2,447,677.6 for the euro area, the value of
    the 2019-01-31 flash), which no one could know before that flash: the vintage opens at
    2019-01-31 11:00 Luxembourg, not at the end of 2019-01-11, and the flash's own vintage,
    which repeats it, adds nothing."""
    quarters = ["2017-Q4", "2018-Q1", "2018-Q2", "2018-Q3", "2018-Q4"]
    levels = {"2019-01-11": [2_407_000.0, 2_416_000.0, 2_434_000.0, 2_442_215.2, 2_447_677.6],
              "2019-01-31": [2_407_000.0, 2_416_000.0, 2_434_000.0, 2_442_215.2, 2_447_677.6]}
    (record,) = _run(tmp_path, FLASH_2019, quarters, levels).records
    assert (record.vintage_key, record.available_at) == ("2019-01-11", datetime(2019, 1, 31, 10, 0, tzinfo=UTC))
    assert (record.payload["revdate_kind"], record.payload["release_code"]) == \
        ("vintage_ahead_of_release", "2-31012019-ap")


def test_a_missing_feed_page_leaves_the_vintage_a_gap_not_an_early_opening(tmp_path: Path) -> None:
    """Without the feed page that holds 2-31012019-ap, nothing shows when 2018-Q4 was first
    released: the vintage of 2019-01-11 must not open at the end of 2019-01-11, 20 days before
    the flash, as it did when the page was missing."""
    quarters = ["2017-Q4", "2018-Q1", "2018-Q2", "2018-Q3", "2018-Q4"]
    levels = {"2019-01-11": [2_407_000.0, 2_416_000.0, 2_434_000.0, 2_442_215.2, 2_447_677.6]}
    _run(tmp_path, FLASH_2019, quarters, levels)
    (tmp_path / "feed/page-3.xml").unlink()
    selection = {"geos": ["EA"], "s_adj": ["SCA"], "quarters": {"from": "2018-Q4", "to": "2018-Q4"},
                 "revdates": None, "feed_pages": [3]}
    run = EurostatGdpAdapter(tmp_path, selection).run(run_id="t")
    assert not run.records
    assert [gap.reason for gap in run.gaps] == ["feed_unavailable:FileNotFoundError",
                                                "quarter_release_unknown:2018-Q4:2019-01-11:EA:SCA"]


def test_a_changed_base_quarter_is_a_new_version_of_the_growth(tmp_path: Path) -> None:
    revised = [*LEVELS_2020[:3], 2_790_000.0, LEVELS_2020[4]]
    run = _run(tmp_path, FLASH_2020, QUARTERS_2020, {"2020-07-31": LEVELS_2020, "2020-08-14": revised})
    versions = {record.vintage_key: record.payload for record in run.records}
    assert sorted(versions) == ["2020-07-31", "2020-08-14"]
    assert versions["2020-08-14"]["value"] == versions["2020-07-31"]["value"]
    assert (versions["2020-08-14"]["growth_qoq_pct"], versions["2020-08-14"]["change"]) == (-11.8, "revision")


def test_a_missing_vintage_file_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path / "raw")
    run = EurostatGdpAdapter(tmp_path / "absent", selection).run(run_id="t")
    assert [gap.reason for gap in run.gaps] == ["feed_unavailable:FileNotFoundError",
                                                "capture_unavailable:FileNotFoundError"]
    assert not run.records
