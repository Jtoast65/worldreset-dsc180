"""NASA GISTEMP, from the real sample and Wayback copies made from it.

The sample (``samples/nasa-gistemp``) holds today's GLB.Ts+dSST.txt and .csv and
release_dates.html as served on 2026-12-02, read for 2019-06, 2023-07 and 2026-10, with no
Wayback copies (the cloud host is refused by the Archive): the first copy held is the starting
state, so its months open at its capture time. The copy rules are tested with copies made from
today's txt, cut back to earlier vintages.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.nasa_gistemp import title
from worldreset.adapters.nasa_gistemp.acquire import FILES, RELEASE_DATES
from worldreset.adapters.nasa_gistemp.adapter import NasaGistempAdapter
from worldreset.adapters.nasa_gistemp.tables import read_csv, read_txt, release_times
from worldreset.adapters.wayback import copy_url
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "nasa-gistemp"
MONTHS = ["2026-08", "2026-09", "2026-10"]


def write_sample(raw_root: Path) -> dict[str, Any]:
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return NasaGistempAdapter(raw_root, selection).run(run_id="test")


def sample_records(tmp_path: Path) -> list[Record]:
    return list(_run(tmp_path, write_sample(tmp_path)).records)


def _today(raw_root: Path, selection: dict[str, Any]) -> str:
    return (raw_root / selection["today"]["v4_txt"]).read_text()


def _vintage(text: str, last: str, changes: dict[str, int] | None = None) -> str:
    """Today's txt as of an earlier vintage: the months of 2026 after ``last`` set to "****",
    and ``changes`` {YYYY-MM: value} applied."""
    lines = []
    for line in text.splitlines():
        cells = line.split()
        if cells and cells[0] in {month[:4] for month in (changes or {})} | {"2026"} and len(cells) >= 13:
            for month in range(1, 13):
                key = f"{cells[0]}-{month:02d}"
                if cells[0] == "2026" and key > last:
                    cells[month] = "****"
                if changes and key in changes:
                    cells[month] = str(changes[key])
            line = "  ".join(cells)
        lines.append(line)
    return "\n".join(lines) + "\n"


def _copy(raw_root: Path, selection: dict[str, Any], stamp: str, text: str) -> None:
    name = f"wayback/{stamp}/v4_txt-GLB.Ts+dSST.txt"
    url = copy_url(stamp, FILES["v4_txt"])
    now = datetime(2026, 12, 2, tzinfo=UTC)
    record_capture(raw_root, name, url, text.encode(), captured_at=now, final_url=url,
                   content_type="text/plain")
    record_capture(raw_root, f"{name}.headers.json", url, b"{}\n", captured_at=now)
    selection["copies"].append({"kind": "v4_txt", "file": name})


def _one(run: AdapterRun, record_id: str) -> Record:
    found = [r for r in run.records if r.record_id == record_id]
    assert len(found) == 1, (record_id, [r.record_id for r in run.records])
    return found[0]


def test_the_first_copy_held_opens_at_its_capture(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    record = _one(run, "nasa-gistemp:2026-10:2026-10")
    assert record.payload["anomaly_c"] == 1.55 and record.payload["anomaly_centi_c"] == 155
    assert record.available_at == datetime.fromisoformat(record.provenance["acquired_at"])
    assert (record.availability.precision, record.availability.basis) == ("exact", "exact_payload_capture")
    assert (title(record) or "").startswith("GISTEMP global land-ocean anomaly 2026-10")
    # The csv, captured after the txt, prints the same values: no second version.
    assert len(run.records) == 3 and not run.gaps


def test_the_txt_and_csv_agree_and_release_times_are_read(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    assert read_txt(_today(tmp_path, selection)) == \
        read_csv((tmp_path / selection["today"]["v4_csv"]).read_text())
    times = release_times((tmp_path / selection["today"]["release_dates"]).read_text())
    assert times["2026-10"] == (datetime(2026, 11, 12, 16, 0, tzinfo=UTC), "exact")    # 11:00 EST
    assert times["2025-12"] == (datetime(2026, 1, 14, 14, 0, tzinfo=UTC), "exact")    # annual, 09:00


def test_a_new_vintage_opens_at_its_release_time(tmp_path: Path) -> None:
    selection = {**write_sample(tmp_path), "months": MONTHS}
    text = _today(tmp_path, selection)
    _copy(tmp_path, selection, "20261001120000", _vintage(text, "2026-08"))
    _copy(tmp_path, selection, "20261012120000", _vintage(text, "2026-09"))
    _copy(tmp_path, selection, "20261113120000", _vintage(text, "2026-10", {"2026-08": 141}))
    run = _run(tmp_path, selection)
    assert _one(run, "nasa-gistemp:2026-08:2026-08").available_at == datetime(2026, 10, 1, 12, tzinfo=UTC)
    first = _one(run, "nasa-gistemp:2026-09:2026-09")
    assert first.available_at == datetime(2026, 10, 9, 15, 0, tzinfo=UTC)               # 11:00 EDT
    assert first.availability.basis == "source_declared_time"
    assert _one(run, "nasa-gistemp:2026-10:2026-10").available_at == datetime(2026, 11, 12, 16, tzinfo=UTC)
    # The October vintage revised August (142 -> 141): a version at the release.
    revised = _one(run, "nasa-gistemp:2026-08:2026-10")
    assert revised.payload["anomaly_centi_c"] == 141
    assert revised.available_at == datetime(2026, 11, 12, 16, tzinfo=UTC)
    # Today's copies print August as 142 again: a version at today's capture.
    assert [r.payload["anomaly_centi_c"] for r in run.records if r.logical_key == "2026-08"] == [142, 141, 142]
    assert not run.gaps


def test_a_capture_after_the_release_lacking_the_month_delays_it(tmp_path: Path) -> None:
    selection = {**write_sample(tmp_path), "months": MONTHS}
    text = _today(tmp_path, selection)
    _copy(tmp_path, selection, "20261012120000", _vintage(text, "2026-09"))
    _copy(tmp_path, selection, "20261112180000", _vintage(text, "2026-09"))   # after 16:00 UTC
    _copy(tmp_path, selection, "20261113120000", _vintage(text, "2026-10"))
    run = _run(tmp_path, selection)
    late = _one(run, "nasa-gistemp:2026-10:2026-10")
    assert late.available_at == datetime(2026, 11, 13, 12, tzinfo=UTC)
    assert late.availability.basis == "exact_payload_capture"


def test_a_month_with_no_copy_of_its_own_release_is_a_gap(tmp_path: Path) -> None:
    selection = {**write_sample(tmp_path), "months": MONTHS}
    text = _today(tmp_path, selection)
    _copy(tmp_path, selection, "20261001120000", _vintage(text, "2026-08"))
    _copy(tmp_path, selection, "20261113120000", _vintage(text, "2026-10"))
    run = _run(tmp_path, selection)
    assert [gap.reason for gap in run.gaps] == ["first_print_not_held:2026-09"]
    assert _one(run, "nasa-gistemp:2026-09:2026-10").available_at == datetime(2026, 11, 12, 16, tzinfo=UTC)


def test_a_correction_within_a_vintage_opens_at_its_capture(tmp_path: Path) -> None:
    selection = {**write_sample(tmp_path), "months": MONTHS}
    text = _today(tmp_path, selection)
    _copy(tmp_path, selection, "20261113120000", _vintage(text, "2026-10", {"2026-10": 154}))
    run = _run(tmp_path, selection)
    assert _one(run, "nasa-gistemp:2026-10:2026-10").payload["anomaly_centi_c"] == 154
    # Today's file is of the same vintage and prints 155: a correction at its capture time.
    [corrected] = [r for r in run.records if r.logical_key == "2026-10" and "@" in r.vintage_key]
    assert corrected.payload["anomaly_centi_c"] == 155
    assert corrected.available_at == datetime.fromisoformat(corrected.provenance["acquired_at"])


def test_an_unreadable_copy_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    _copy(tmp_path, selection, "20261001120000", "<html>Service unavailable</html>")
    run = _run(tmp_path, selection)
    assert [gap.reason for gap in run.gaps] == ["table_unreadable:v4_txt:ValueError"]
    assert RELEASE_DATES.endswith("release_dates.html")
