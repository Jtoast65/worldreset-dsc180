"""BTOS AI questions, from the real sample and workbooks made in its layout.

The sample (``samples/census-btos``) holds National.xlsx and AI Core Questions.xlsx as served
on 2026-12-02, read for 202319, 202520 and 202524, with no Wayback copies (the cloud host is
refused by the Archive). Today's National.xlsx prints the AI questions with the "Super
Intelligence (SI)" label, which no period first printed, so 202524 is a Gap in the sample.
"""

from __future__ import annotations

import io
import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import openpyxl

from worldreset.adapters.capture import record_capture
from worldreset.adapters.census_btos import title
from worldreset.adapters.census_btos.adapter import CensusBtosAdapter
from worldreset.adapters.wayback import copy_url
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "census-btos"
CAPTURED = datetime(2026, 12, 2, tzinfo=UTC)
NATIONAL = "https://www.census.gov/hfp/btos/downloads/National.xlsx"
UPDATED = ("In the last two weeks, did this business use Artificial Intelligence (AI) in any of its "
           "business functions? (Examples of AI: machine learning, natural language processing, "
           "virtual agents, voice recognition, etc.)")
ORIGINAL = ("In the last two weeks, did this business use Artificial Intelligence (AI) in producing "
            "goods or services? (Examples of AI: machine learning, natural language processing, "
            "virtual agents, voice recognition, etc.)")


def write_sample(raw_root: Path) -> dict[str, Any]:
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return CensusBtosAdapter(raw_root, selection).run(run_id="test")


def sample_records(tmp_path: Path) -> list[Record]:
    return list(_run(tmp_path, write_sample(tmp_path)).records)


def _one(run: AdapterRun, period: str, answer: str, question_start: str) -> Record:
    found = [r for r in run.records if r.payload["period"] == period and r.payload["answer"] == answer
             and r.payload["question"].startswith(question_start)]
    assert len(found) == 1, (period, answer, len(found))
    return found[0]


def test_original_wording_opens_at_the_end_of_its_publication_day(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    # 202319 and 202320 were published with the first AI rows, 2023-10-26.
    first = _one(run, "202319", "Yes", ORIGINAL[:60])
    assert first.available_at == datetime(2023, 10, 27, 3, 59, 59, 999999, tzinfo=UTC)
    assert (first.payload["estimate"], first.payload["standard_error"]) == (3.7, 0.11)
    assert first.payload["question"] == ORIGINAL and first.payload["wording"] == "original"
    last = _one(run, "202520", "Yes", ORIGINAL[:60])
    assert last.available_at == datetime(2025, 10, 10, 3, 59, 59, 999999, tzinfo=UTC)
    assert last.payload["estimate"] == 10.0
    assert (last.availability.precision, last.availability.basis) == ("day", "source_declared_time")
    assert title(last).startswith("BTOS 202520, US: In the last two weeks")


def test_todays_relabelled_question_is_never_a_first_print(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    assert not [r for r in run.records if r.payload["period"] == "202524"]
    assert [gap.reason for gap in run.gaps] == \
        ["question_relabelled_in_first_copy_held:national:202524:17_rows"]
    assert not [r for r in run.records if "Super Intelligence" in r.payload["question"]]


# Workbooks in the level files' layout ------------------------------------------------------

def _workbook(periods: dict[str, str], question: str = UPDATED) -> bytes:
    """A National.xlsx with one AI question's Yes row: {period: estimate} and the dates sheet."""
    book = openpyxl.Workbook()
    for index, name in enumerate(("Response Estimates", "Response Standard Errors")):
        sheet = book.active if index == 0 else book.create_sheet()
        sheet.title = name
        columns = sorted(periods, reverse=True)
        sheet.append(["Question ID", "Question", "Answer ID", "Answer", *columns])
        sheet.append([7, question, 1, "Yes", *[periods[p] if index == 0 else "0.20%" for p in columns]])
    dates = book.create_sheet("Collection and Reference Dates")
    dates.append(["Sample Year", "Cycle", "Panel", "Smpdt", "Collection Start", "Col End",
                  "Reference Period Start", "Ref End", "Publication Date"])
    for period, day in (("202520", date(2025, 10, 9)), ("202524", date(2025, 12, 4))):
        dates.append([None, None, None, period, None, None, None, None, day])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _with_copies(raw_root: Path, selection: dict[str, Any],
                 copies: list[tuple[str, bytes]]) -> None:
    """Save Wayback copies of National.xlsx at the given timestamps, and their listing."""
    rows = [["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"]]
    saved = {}
    for stamp, body in copies:
        digest = f"D{stamp}"
        name = f"wayback/{stamp}/National.xlsx"
        url = copy_url(stamp, NATIONAL)
        record_capture(raw_root, name, url, body, captured_at=CAPTURED, final_url=url,
                       content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        rows.append(["gov,census)/hfp/btos/downloads/national.xlsx", stamp, NATIONAL,
                     "application/octet-stream", "200", digest, "1"])
        saved[digest] = name
    record_capture(raw_root, "wayback-listings/National.xlsx.json", "https://web.archive.org/cdx/search/cdx",
                   json.dumps(rows).encode(), captured_at=CAPTURED, content_type="application/json")
    selection["copies"] = {"national": {"listing": "wayback-listings/National.xlsx.json",
                                        "copies": saved}}


def test_a_copy_from_before_the_relabel_gives_the_question_as_first_printed(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    _with_copies(tmp_path, selection, [("20251205120000", _workbook({"202524": "17.3%"}))])
    run = _run(tmp_path, selection)
    record = _one(run, "202524", "Yes", UPDATED[:60])
    assert record.payload["question"] == UPDATED and record.payload["wording"] == "updated"
    assert record.available_at == datetime(2025, 12, 5, 4, 59, 59, 999999, tzinfo=UTC)   # EST
    assert record.payload["estimate"] == 17.3
    assert "web.archive.org" in record.provenance["url"]
    assert not run.gaps


def test_a_capture_after_publication_without_the_period_delays_it(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    _with_copies(tmp_path, selection, [("20251205120000", _workbook({"202520": "10.0%"}, UPDATED)),
                                       ("20251206153000", _workbook({"202524": "17.3%"}))])
    run = _run(tmp_path, selection)
    record = _one(run, "202524", "Yes", UPDATED[:60])
    assert record.available_at == datetime(2025, 12, 6, 15, 30, tzinfo=UTC)
    assert (record.availability.precision, record.availability.basis) == ("exact", "exact_payload_capture")


def test_an_original_period_missing_after_publication_opens_at_its_first_capture(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    # 202520 (published 2025-10-09) was not in the file on 2025-11-20; it was on 2025-11-22.
    _with_copies(tmp_path, selection, [("20251120100000", _workbook({"202319": "3.7%", "202519": "9.9%"}, ORIGINAL)),
                                       ("20251122152700", _workbook({"202319": "3.7%", "202520": "10.0%"}, ORIGINAL)),
                                       ("20251205120000", _workbook({"202524": "17.3%"}))])
    run = _run(tmp_path, selection)
    record = _one(run, "202520", "Yes", ORIGINAL[:60])
    assert record.available_at == datetime(2025, 11, 22, 15, 27, tzinfo=UTC)
    # 202319 is in every capture: the end of 2023-10-26 stands.
    assert _one(run, "202319", "Yes", ORIGINAL[:60]).available_at == \
        datetime(2023, 10, 27, 3, 59, 59, 999999, tzinfo=UTC)


def test_missing_files_are_gaps(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    (tmp_path / selection["files"]["ai_core"]).unlink()
    run = _run(tmp_path, selection)
    assert any(gap.reason.startswith("ai_core_unavailable") for gap in run.gaps)
    assert not [r for r in run.records if r.payload["wording"] == "original"]
    (tmp_path / selection["files"]["national"]).unlink()
    run = _run(tmp_path, selection)
    assert not run.records and run.gaps[0].reason.startswith("publication_dates_unavailable")
