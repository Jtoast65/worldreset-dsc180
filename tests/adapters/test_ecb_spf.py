"""ECB SPF: consensus Records, Available-at and Gaps from small synthetic Raw captures."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.ecb_spf.adapter import EcbSpfAdapter, bin_labels, percentile
from worldreset.core.models import Record

CAPTURED = datetime(2026, 11, 10, 18, 0, tzinfo=UTC)
BASE = "https://www.ecb.europa.eu/stats/prices/indic/forecast/shared/files/"
# HICP bins of 2024Q3 (one point wide, 15 bins) and of 2024Q4 (half a point, 13 bins): the ECB
# changed the inflation bin set between these two rounds.
OLD_BINS = ("TN1_0,FN1_0TN0_6,FN0_5TN0_1,F0_0T0_4,F0_5T0_9,F1_0T1_4,F1_5T1_9,F2_0T2_4,F2_5T2_9,"
            "F3_0T3_4,F3_5T3_9,F4_0T4_4,F4_5T4_9,F5_0")
NEW_BINS = ("TN0_8,FN0_7TN0_3,FN0_2T0_2,F0_3T0_7,F0_8T1_2,F1_3T1_7,F1_8T2_2,F2_3T2_7,F2_8T3_2,"
            "F3_3T3_7,F3_8T4_2,F4_3T4_7,F4_8")
UNEM_BINS = "T6_5,F6_5T6_9,F7_0T7_4,F7_5T7_9"


def _bins(spec: dict[int, str], width: int) -> str:
    return ",".join(spec.get(index, "") for index in range(width))


ROUND_Q3 = (
    "INFLATION EXPECTATIONS; YEAR-ON-YEAR CHANGE IN HICP,,,\n"
    f"TARGET_PERIOD,FCT_SOURCE,POINT,{OLD_BINS},,\n"
    f"2025,1,2.0,{_bins({6: '40', 7: '60'}, 14)},,\n"
    f"2025,2,2.4,{_bins({7: '50', 8: '50'}, 14)},,\n"
    f"2025,3,2.2,{_bins({}, 14)},,\n"                          # a point, no distribution
    f"2025,4,,{_bins({6: '100'}, 14)},,\n"                      # a distribution, no point
    f"2025,5,1.8,{_bins(dict.fromkeys(range(14), '0'), 14)},,\n"   # zeros: no distribution
    f"2025Jun,1,2.1,{_bins({7: '100'}, 14)},,\n"
    f"2029,1,2.0,{_bins({7: '100'}, 14)},,\n"
    ",,,\n"
    "EXPECTED UNEMPLOYMENT RATE; PERCENTAGE OF LABOUR FORCE,,,\n"
    f"TARGET_PERIOD,FCT_SOURCE,POINT,{UNEM_BINS}\n"
    "2025,1,6.5,0,50,50,0\n"
    ",,,\n"
    "ASSUMPTIONS,,,\n"
    "TARGET_PERIOD,FCT_SOURCE,IR,OIL,USD,LAB\n"
    "2025,1,3.5,80,1.08,3.1\n"
)
ROUND_Q4 = (
    "INFLATION EXPECTATIONS; YEAR-ON-YEAR CHANGE IN HICP,,,\n"
    f"TARGET_PERIOD,FCT_SOURCE,POINT,{NEW_BINS},,,\n"
    f"2025,1,1.9,{_bins({6: '70', 7: '30'}, 13)},,,\n"
    f"2025,2,.9,{_bins({4: '100'}, 13)},,,\n"                   # the ECB's ".9"
    f"2025,3,2.0,{_bins({6: '100'}, 13)},,,\n"
)
CALENDAR = [
    "European Central Bank Survey of Professional Forecasters (SPF)",
    "SPF round   Questionnaire sent out   Deadline to reply   Results published",
    "1999Q1      05/02/1999        12/02/1999        not published",
    "2024Q3      02/07/2024        04/07/2024        19/07/2024",
    "2024Q4      01/10/2024        03/10/2024        18/10/2024",
    "2025Q1      07/01/2025        09/01/2025        31/01/2025",
]


def text_pdf(lines: list[str]) -> bytes:
    """A one-page PDF whose text layer holds ``lines``, like the ECB's round calendar."""
    content = "BT /F1 9 Tf 40 800 Td 12 TL " + " ".join(f"({line}) '" for line in lines) + " ET"
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"),
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               f"<< /Length {len(content)} >>\nstream\n{content}\nendstream"]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode()
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n"
            "%%EOF\n").encode()
    return out


def _zip(members: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in members.items():
            archive.writestr(name, text)
    return buffer.getvalue()


def _write(raw_root: Path, members: dict[str, str]) -> None:
    record_capture(raw_root, "SPF_individual_forecasts.zip", BASE + "SPF_individual_forecasts.zip",
                   _zip(members), captured_at=CAPTURED, content_type="application/zip")
    record_capture(raw_root, "SPF_rounds_dates.pdf", BASE + "SPF_rounds_dates.pdf",
                   text_pdf(CALENDAR), captured_at=CAPTURED, content_type="application/pdf")


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Two rounds between which the HICP bin set changes, and the round calendar."""
    _write(raw_root, {"2024Q3.csv": ROUND_Q3, "2024Q4.csv": ROUND_Q4})
    return {"start_round": "2024Q3", "end_round": "2024Q4"}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_each_round_opens_at_the_end_of_its_results_day_in_frankfurt(tmp_path: Path) -> None:
    run = EcbSpfAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run.records)
    # Both rounds' views of HICP 2025, each its own Record (the round is a filter, not a version).
    q3, q4 = records["2024Q3:HICP:2025"], records["2024Q4:HICP:2025"]
    assert q3.available_at == datetime(2024, 7, 19, 21, 59, 59, 999999, tzinfo=UTC)
    assert q4.available_at == datetime(2024, 10, 18, 21, 59, 59, 999999, tzinfo=UTC)
    assert q3.availability.reference.endswith("#round=2024Q3;results_published=2024-07-19")
    assert (q3.availability.precision, q3.availability.source_local_zone) == ("day", "Europe/Berlin")
    assert sorted(records) == ["2024Q3:HICP:2025", "2024Q3:HICP:2025Jun", "2024Q3:HICP:2029",
                               "2024Q3:UNEM:2025", "2024Q4:HICP:2025"]
    assert not run.gaps
    assert run.manifest.complete_coverage_frontier == datetime(2024, 10, 18, 21, 59, 59, 999999,
                                                               tzinfo=UTC)


def test_the_consensus_of_one_round_in_its_own_bins(tmp_path: Path) -> None:
    records = _by_key(EcbSpfAdapter(tmp_path, write_sample(tmp_path)).run(run_id="t").records)
    q3 = records["2024Q3:HICP:2025"].payload
    # Points of forecasters 1, 2, 3 and 5; forecaster 4 gave none.
    assert (q3["n_point"], q3["mean_point"]) == (4, pytest.approx(2.1))
    assert (q3["p25_point"], q3["p75_point"]) == (pytest.approx(1.95), pytest.approx(2.25))
    # Distributions of forecasters 1, 2 and 4: 3 gave none and 5 only zeros. Blank bins are 0.
    assert q3["n_distribution"] == 3
    buckets = {b["source_range"]: (b["range"], b["probability_percent"]) for b in q3["buckets"]}
    assert len(buckets) == 14
    assert buckets["F1_5T1_9"] == ("1.5 to 1.9", pytest.approx(140 / 3))
    assert buckets["F2_0T2_4"] == ("2.0 to 2.4", pytest.approx(110 / 3))
    assert buckets["TN1_0"] == ("below -1.0", 0.0) and buckets["F5_0"] == ("5.0 or above", 0.0)
    assert (q3["round"], q3["topic"], q3["target_period"], q3["horizon"], q3["unit"]) == (
        "2024:Q3", "HICP", "2025", "calendar year", "% y/y")
    assert q3["topic_label"].startswith("HICP inflation")
    # The next round prints its own, narrower bins; nothing is remapped.
    q4 = records["2024Q4:HICP:2025"].payload
    assert [b["source_range"] for b in q4["buckets"]] == NEW_BINS.split(",")
    assert q4["buckets"][0]["range"] == "-0.8 or below"
    assert q4["mean_point"] == pytest.approx(1.6) and q4["n_point"] == 3
    assert records["2024Q3:HICP:2025Jun"].payload["horizon"] == "rolling"
    assert records["2024Q3:HICP:2029"].payload["horizon"] == "longer term"
    assert records["2024Q3:UNEM:2025"].payload["unit"] == "% of labour force"


def test_a_round_missing_from_the_zip_or_the_calendar_is_a_gap(tmp_path: Path) -> None:
    _write(tmp_path, {"2024Q3.csv": ROUND_Q3, "2024Q4.csv": ROUND_Q4})
    run = EcbSpfAdapter(tmp_path, {"start_round": "2024Q4", "end_round": "2025Q2"}).run(run_id="t")
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("SPF_rounds_dates.pdf", "no_results_day_in_calendar"),          # 2025Q2
        ("SPF_individual_forecasts.zip:2025Q1.csv", "round_csv_missing")]
    assert {record.logical_key.split(":")[0] for record in run.records} == {"2024Q4"}


def test_an_unknown_section_fails_the_round_closed(tmp_path: Path) -> None:
    _write(tmp_path, {"2024Q3.csv": ROUND_Q3.replace("ASSUMPTIONS", "WAGE EXPECTATIONS"),
                      "2024Q4.csv": ROUND_Q4})
    run = EcbSpfAdapter(tmp_path, {"start_round": "2024Q3", "end_round": "2024Q4"}).run(run_id="t")
    assert [gap.reason.split(":")[0] for gap in run.gaps] == ["unrecognised_round"]
    assert {record.logical_key.split(":")[0] for record in run.records} == {"2024Q4"}


def test_a_missing_calendar_is_a_gap(tmp_path: Path) -> None:
    run = EcbSpfAdapter(tmp_path, {"start_round": "2024Q3", "end_round": "2024Q4"}).run(run_id="t")
    assert [gap.reason for gap in run.gaps] == ["capture_unavailable:FileNotFoundError"]
    assert not run.records


def test_bin_labels_and_percentiles() -> None:
    assert bin_labels(["T4_0", "F4_0T4_4", "F4_5"]) == ["below 4.0", "4.0 to 4.4", "4.5 or above"]
    assert bin_labels(["TN0_8", "FN0_7TN0_3"]) == ["-0.8 or below", "-0.7 to -0.3"]
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.25) == pytest.approx(1.75)    # numpy's default
    assert percentile([5.0], 0.75) == 5.0


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: consensus rows of two rounds."""
    return list(EcbSpfAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
