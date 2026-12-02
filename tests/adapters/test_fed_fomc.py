"""FOMC documents and target ranges: from the real sample and pages made from it.

The sample (``samples/fed-fomc``) holds the Board's press-release listing as served on
2026-12-02 and the pages read for four days: the minutes of the 2019-07-30/31 meeting (released
2019-08-21), the Sunday 17:00 statement of 2020-03-15 and its Implementation Note, the statement
of 2022-05-04 and the 75 bp hike of 2022-06-15 with its note and projection tables. Every page
there was last updated on its release day, so each is its own first print.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.fed_fomc import title
from worldreset.adapters.fed_fomc.adapter import FedFomcAdapter
from worldreset.adapters.fed_fomc.pages import rate, target_range
from worldreset.adapters.wayback import copy_url
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "fed-fomc"
CAPTURED = datetime(2026, 12, 2, tzinfo=UTC)
SEP = "/monetarypolicy/fomcprojtabl20220615.htm"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample's files and selection, copied under ``raw_root``."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return FedFomcAdapter(raw_root, selection).run(run_id="test")


def _by_key(run: AdapterRun) -> dict[str, list[Record]]:
    out: dict[str, list[Record]] = {}
    for record in run.records:
        out.setdefault(record.logical_key, []).append(record)
    return out


def _edited(raw_root: Path, selection: dict[str, Any], path: str, name: str,
            updated: str | None = None, **changes: str) -> str:
    """Save ``path``'s sample page with strings replaced (and its Last Update set to
    ``updated``) as the Raw capture ``name``, point the selection at it and return the name."""
    markup = (SAMPLE / selection["pages"][path]["file"]).read_bytes().decode("utf-8")
    if updated is not None:
        markup = re.sub(r'(id="lastUpdate"[^>]*>\s*Last Update:\s*)[A-Z][a-z]+ \d{1,2}, \d{4}',
                        rf"\g<1>{updated}", markup)
    for old, new in changes.items():
        assert old in markup, old
        markup = markup.replace(old, new)
    record_capture(raw_root, name, "https://www.federalreserve.gov" + path, markup.encode(),
                   captured_at=CAPTURED, content_type="text/html")
    selection["pages"][path]["file"] = name
    return name


def _copy(raw_root: Path, path: str, stamp: str, markup: bytes) -> str:
    filename = f"wayback/{stamp}/{Path(path).name}"
    url = copy_url(stamp, "https://www.federalreserve.gov" + path)
    record_capture(raw_root, filename, url, markup, captured_at=CAPTURED,
                   content_type="text/html", final_url=url)
    record_capture(raw_root, f"{filename}.headers.json", url, b"{}", captured_at=CAPTURED,
                   content_type="application/json", final_url=url)
    return filename


LATER = {"updated": "July 05, 2022"}


def test_each_document_opens_at_its_listing_time(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    assert run.gaps == ()
    opens = {key: [(r.payload_kind, r.available_at) for r in records]
             for key, records in _by_key(run).items()}
    two_pm_edt = datetime(2022, 6, 15, 18, 0, tzinfo=UTC)
    assert opens == {
        "fomcminutes20190731": [("minutes", datetime(2019, 8, 21, 18, 0, tzinfo=UTC))],
        # Sunday 2020-03-15 at 5:00 p.m. EDT.
        "monetary20200315a": [("statement", datetime(2020, 3, 15, 21, 0, tzinfo=UTC))],
        "monetary20200315a1": [("implementation_note", datetime(2020, 3, 15, 21, 0, tzinfo=UTC))],
        "target_range:2020-03-15": [("target_range", datetime(2020, 3, 15, 21, 0, tzinfo=UTC))],
        "monetary20220504a": [("statement", datetime(2022, 5, 4, 18, 0, tzinfo=UTC))],
        "monetary20220504a1": [("implementation_note", datetime(2022, 5, 4, 18, 0, tzinfo=UTC))],
        "target_range:2022-05-04": [("target_range", datetime(2022, 5, 4, 18, 0, tzinfo=UTC))],
        "monetary20220615a": [("statement", two_pm_edt)],
        "monetary20220615a1": [("implementation_note", two_pm_edt)],
        "target_range:2022-06-15": [("target_range", two_pm_edt)],
        "fomcprojtabl20220615": [("sep", two_pm_edt)],
    }


def test_the_target_range_rows(tmp_path: Path) -> None:
    rows = {r.payload["meeting"]: r.payload for r in _run(tmp_path, write_sample(tmp_path)).records
            if r.payload_kind == "target_range"}
    hike = rows["2022-06-15"]
    assert {k: hike[k] for k in ("lower", "upper", "range_printed", "action", "change_bp",
                                 "change_bp_from", "reserve_rate", "reserve_rate_name",
                                 "on_rrp_rate", "scheduled")} == {
        # The statement prints "1‑1/2 to 1-3/4 percent" with a U+2011 hyphen and no change; the
        # 75 bp is the move from 2022-05-04's 3/4 to 1 percent. George's dissent ("to raise ...
        # by 0.5 percentage point") is not the decision.
        "lower": 1.5, "upper": 1.75, "range_printed": "1-1/2 to 1-3/4 percent", "action": "raise",
        "change_bp": 75, "change_bp_from": "previous_statement", "reserve_rate": 1.65,
        "reserve_rate_name": "IORB", "on_rrp_rate": 1.55, "scheduled": True}
    sunday = rows["2020-03-15"]
    # The statement before it (2020-03-03) is not in the sample: the change is not stated.
    assert (sunday["lower"], sunday["upper"], sunday["action"], sunday["change_bp"],
            sunday["reserve_rate_name"], sunday["reserve_rate"], sunday["scheduled"]) == (
        0.0, 0.25, "lower", None, "IOER", 0.1, False)


def test_documents_carry_their_text_and_meeting(tmp_path: Path) -> None:
    records = {r.logical_key: r for r in _run(tmp_path, write_sample(tmp_path)).records}
    statement = records["monetary20220615a"].payload
    assert statement["meeting"] == "2022-06-15" and statement["doc_type"] == "statement"
    assert "decided to raise the target range for the federal funds rate" in statement["text"]
    assert "Share" not in statement["text"].split("\n")
    sep = records["fomcprojtabl20220615"].payload
    assert "Summary of Economic Projections" in sep["text"] or "economic projections" in sep["text"].lower()
    assert records["fomcminutes20190731"].payload["meeting"] == "2019-07-31"
    assert title(records["target_range:2022-06-15"]) == (
        "Federal funds target range after the FOMC meeting of 2022-06-15: 1.5-1.75% (raise, +75 bp)")
    assert title(records["monetary20220615a"]) == (
        "FOMC statement, meeting of 2022-06-15 (released 2022-06-15 14:00 ET)")


def test_a_page_updated_later_without_a_copy_is_a_gap_and_a_revision(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    _edited(tmp_path, selection, SEP, "pages/edited/fomcprojtabl20220615.htm", **LATER)
    run = _run(tmp_path, selection)
    assert [(g.locator, g.reason) for g in run.gaps] == [
        ("pages/edited/fomcprojtabl20220615.htm",
         "first_print:last_update_after_release_day_and_no_release_day_copy")]
    sep = _by_key(run)["fomcprojtabl20220615"]
    # The end of 2022-07-05 in New York (EDT).
    assert [(r.vintage_key, r.available_at) for r in sep] == [
        ("revised_2022-07-05", datetime(2022, 7, 6, 3, 59, 59, 999999, tzinfo=UTC))]


def test_a_release_day_copy_is_the_first_print_and_a_changed_page_a_revision(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    original = (SAMPLE / selection["pages"][SEP]["file"]).read_bytes()
    selection["pages"][SEP]["copy"] = _copy(tmp_path, SEP, "20220615183000", original)
    # Two counts changed after release, as on 2023-06-14 (Xinyue's example).
    _edited(tmp_path, selection, SEP, "pages/edited/fomcprojtabl20220615.htm", **LATER,
            **{"Summary of Economic Projections": "Summary of Economic Projections (revised)"})
    run = _run(tmp_path, selection)
    assert run.gaps == ()
    sep = _by_key(run)["fomcprojtabl20220615"]
    assert [(r.vintage_key, r.available_at) for r in sep] == [
        ("first_print", datetime(2022, 6, 15, 18, 0, tzinfo=UTC)),
        ("revised_2022-07-05", datetime(2022, 7, 6, 3, 59, 59, 999999, tzinfo=UTC))]
    assert sep[0].provenance["url"].startswith("https://web.archive.org/web/20220615183000id_/")


def test_a_copy_equal_to_todays_page_is_one_print(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    original = (SAMPLE / selection["pages"][SEP]["file"]).read_bytes()
    selection["pages"][SEP]["copy"] = _copy(tmp_path, SEP, "20220615183000", original)
    _edited(tmp_path, selection, SEP, "pages/edited/fomcprojtabl20220615.htm", **LATER)
    sep = _by_key(_run(tmp_path, selection))["fomcprojtabl20220615"]
    assert [r.vintage_key for r in sep] == ["first_print"]


@pytest.mark.parametrize("stamp", ["20220615170000",     # 1:00 p.m. EDT, before the release
                                   "20220616183000"])    # the next day
def test_a_copy_not_of_the_release_day_after_its_time_is_no_first_print(tmp_path: Path, stamp: str) -> None:
    selection = write_sample(tmp_path)
    original = (SAMPLE / selection["pages"][SEP]["file"]).read_bytes()
    selection["pages"][SEP]["copy"] = _copy(tmp_path, SEP, stamp, original)
    _edited(tmp_path, selection, SEP, "pages/edited/fomcprojtabl20220615.htm", **LATER)
    run = _run(tmp_path, selection)
    assert [g.reason for g in run.gaps] == ["first_print:copy_not_of_the_release_day"]
    assert [r.vintage_key for r in _by_key(run)["fomcprojtabl20220615"]] == ["revised_2022-07-05"]


def test_a_printed_release_time_other_than_the_listings_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    _edited(tmp_path, selection, "/newsevents/pressreleases/monetary20220615a.htm",
            "pages/edited/monetary20220615a.htm",
            **{"For release at 2:00 p.m. EDT": "For release at 2:30 p.m. EDT"})
    run = _run(tmp_path, selection)
    assert [g.reason for g in run.gaps] == ["printed_release_time_disagrees_with_listing"]
    assert "monetary20220615a" not in _by_key(run)


def test_a_missing_page_is_a_gap(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    del selection["pages"][SEP]
    run = _run(tmp_path, selection)
    assert [(g.locator, g.reason) for g in run.gaps] == [(SEP, "page_not_captured")]


@pytest.mark.parametrize(("printed", "value"), [("1-3/4", 1.75), ("1/4", 0.25), ("0", 0.0),
                                                ("5-1/4", 5.25), ("0.75", 0.75)])
def test_rates_as_printed(printed: str, value: float) -> None:
    assert rate(printed) == value


def test_a_cut_printed_in_the_decision_and_a_text_without_a_range() -> None:
    cut = target_range(None, "the Federal Open Market Committee decided today to lower the target "
                             "range for the federal funds rate by 1/2 percentage point, to 1 to "
                             "1‑1/4 percent.")
    assert (cut["lower"], cut["upper"], cut["action"], cut["change_bp"]) == (1.0, 1.25, "lower", -50)
    with pytest.raises(ValueError, match="no target range"):
        target_range(None, "The Committee will continue to monitor the outlook.")


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: each document kind and target_range rows."""
    return list(_run(tmp_path, write_sample(tmp_path)).records)
