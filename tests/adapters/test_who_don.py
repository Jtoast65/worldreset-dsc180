"""WHO notices on the real sample (samples/who-don): Available-at per time-rule branch, the
2020-DON286 pair, PHEIC items dated by their pre-move URLs, Gaps, and the backfill selection."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.wayback import CdxRow
from worldreset.adapters.who_don.acquire import SAMPLE, checked_selection, listing_url, name_chunks
from worldreset.adapters.who_don.adapter import (
    WhoDonAdapter,
    _first_capture,
    page_urls,
    stamp_time,
)
from worldreset.adapters.who_don.backfill_selection import BACKFILL
from worldreset.core.models import AdapterRun, Record, reason_code
from worldreset.core.time_rules import end_of_day

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = ROOT / "samples" / "who-don"
EBOLA_PHEIC = ("17-07-2019-ebola-outbreak-in-the-democratic-republic-of-the-congo-declared-a-"
               "public-health-emergency-of-international-concern")
BRIEFING = "who-director-general-s-opening-remarks-at-the-media-briefing---5-september-2025"
EBOLA_END = "26-06-2020-final-statement-on-the-8th-meeting-of-the-international-health-regulations"
PRESS_CONFERENCE = "13-06-2019-emergency-committee-press-conference---14-june-2019"
EBOLA_EC = ("statement-on-the-meeting-of-the-international-health-regulations-(2005)-emergency-"
            "committee-for-ebola-virus-disease-in-the-democratic-republic-of-the-congo")

# Each PHEIC start and end of 2017-01-01..2026-08-31, checked by hand against the news and
# speeches listings and the pages, and one item that announces it. Polio's PHEIC began on
# 2014-05-05 and its forty-fifth meeting (2026-08-25) continues it; Bundibugyo's second meeting
# (2026-08-28) continues that one; the mpox 2024 end is said only in the 2025-09-05 briefing.
PHEIC_IN_WINDOW = {
    "Ebola DRC start, 2019-07-17": "ebola-outbreak-in-the-democratic-republic-of-the-congo-declared-a-public-health-emergency-of-international-concern",
    "COVID-19 start, 2020-01-30": "statement-on-the-second-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-outbreak-of-novel-coronavirus-(2019-ncov)",
    "Ebola DRC end, 2020-06-26": "final-statement-on-the-8th-meeting-of-the-international-health-regulations",
    "mpox 2022 start, 2022-07-23": "second-meeting-of-the-international-health-regulations-(2005)-(ihr)-emergency-committee-regarding-the-multi-country-outbreak-of-monkeypox",
    "COVID-19 end, 2023-05-05": "statement-on-the-fifteenth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    "mpox 2022 end, 2023-05-11": "fifth-meeting-of-the-international-health-regulations-(2005)-(ihr)-emergency-committee-on-the-multi-country-outbreak-of-monkeypox-(mpox)",
    "mpox 2024 start, 2024-08-14": "who-director-general-declares-mpox-outbreak-a-public-health-emergency-of-international-concern",
    "mpox 2024 end, 2025-09-05": BRIEFING,
    "Bundibugyo Ebola start, 2026-05-17": "epidemic-of-ebola-disease-in-the-democratic-republic-of-the-congo-and-uganda-determined-a-public-health-emergency-of-international-concern",
}

# The real CDX listing of the Ebola declaration's news/item URL from D+2 on (saved 2026-11-13):
# its first capture is 2020-10-21, after WHO's site move; the page's own day is only on the
# news-room/detail URL.
LATER_LISTING_URL = (
    "https://web.archive.org/cdx/search/cdx?url=https%3A%2F%2Fwww.who.int%2Fnews%2Fitem%2F17-07-"
    "2019-ebola-outbreak-in-the-democratic-republic-of-the-congo-declared-a-public-health-"
    "emergency-of-international-concern&output=json&from=20190719&to=20201031&matchType=exact"
    "&fl=timestamp%2Coriginal%2Cdigest%2Cstatuscode%2Clength")
LATER_LISTING = (
    b'[["timestamp","original","digest","statuscode","length"],\n'
    b'["20201021040703","https://www.who.int/news/item/17-07-2019-ebola-outbreak-in-the-democratic-'
    b'republic-of-the-congo-declared-a-public-health-emergency-of-international-concern",'
    b'"Z7LX2N4PBO6B3UEQCMAF5ADCRHQRLIBN","200","15118"]]\n')


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A copy of the real sample (samples/who-don); its selection."""
    shutil.copytree(SAMPLE_DIR, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE_DIR / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the real sample: notices, statements and a speech."""
    return list(WhoDonAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def _run(selection: dict[str, Any], raw_root: Path = SAMPLE_DIR) -> AdapterRun:
    return WhoDonAdapter(raw_root, selection).run(run_id="test")


def _sample_selection(*, drop: str = "", key: str = EBOLA_PHEIC) -> dict[str, Any]:
    """The sample's selection without the CDX listings of ``key`` whose filename holds ``drop``."""
    selection = json.loads((SAMPLE_DIR / "selection.json").read_text())
    selection["captures"] = [entry for entry in selection["captures"]
                             if not (drop and entry.get("key") == key and drop in entry["filename"])]
    return selection


def _end(day: str) -> datetime:
    return end_of_day(date.fromisoformat(day), "UTC")


@pytest.mark.parametrize(("key", "available_at", "item_type", "evidence"), [
    # Displayed before the 2021 migration: the earliest evidence that the notice was out, never
    # before the end of D. Its old page was first captured on D: the end of D.
    ("26-january-2017-mers-saudi-arabia-en", _end("2017-01-26"), "don",
     "https://web.archive.org/web/20170126110558id_/http://www.who.int/csr/don/26-january-2017-"),
    # Its old page's first copy (2018-07-10) says published 2018-07-09 17:15:31, and no listing
    # page links it earlier: it opens then, three days after the date it prints. WHO prints
    # DonId "" here: no DonId.
    ("06-july-2018-ebola-drc-en", datetime(2018, 7, 9, 17, 15, 31, tzinfo=UTC), "don",
     "06-july-2018-ebola-drc/en/#DC.date.published=2018-07-09 17:15:31"),
    # Its old page's first copy (2019-05-10) says published "2019-05-09 00:00:00": a date someone
    # set, equal to the date it prints, so no evidence. The Ebola DRC page links it first at
    # 2019-05-10 19:14:29 (not at 14:15 on 9 May): it opens then.
    ("2019-DON169", datetime(2019, 5, 10, 19, 14, 29, tzinfo=UTC), "don",
     "drc-2018/en/#links=https://www.who.int/csr/don/09-may-2019-ebola-drc/en/"),
    # Dated 11 July 2019; its old page's first copy says published 12 July 18:27:03 and the
    # Ebola DRC page captured 12 July 07:51 and 19:06 does not link it yet. The end of 11 July
    # opened it before it was out.
    ("2019-DON176", datetime(2019, 7, 12, 18, 27, 3, tzinfo=UTC), "don",
     "11-july-2019-ebola-drc/en/#DC.date.published=2019-07-12 18:27:03"),
    # The 2020-DON286 pair keeps its earlier-stamped row, 2020-07-08T22:00Z: Geneva midnight of
    # 9 July, the date the original page printed. Its evidence (the old page's stamp, 9 July
    # 17:09) comes after its UTC date; the Geneva date keeps the end of 9 July.
    ("influenza-a(h1n2)-variant-virus-brazil", _end("2020-07-09"), "don", "; Geneva date 2020-07-09"),
    ("human-infection-with-avian-influenza-a(h10n3)-china", _end("2021-06-10"), "don", "#UrlName="),
    # Re-created 372 days later, no capture before DateCreated: opens at DateCreated.
    ("2022-DON352", datetime(2023, 1, 24, 11, 25, 56, tzinfo=UTC), "don", "&DateCreated="),
    # Re-created 235 days later, but captured on D (21:09): the end of D.
    ("2024-DON514", _end("2024-04-19"), "don",
     "first capture https://web.archive.org/web/20240419210908id_/"),
    # Stamped 2026-05-16T22:00Z, Geneva midnight of 17 May: DateCreated (17 May 09:35:15, lag 1
    # on the UTC date) cannot open it before the end of 17 May, which the stamp may name.
    ("2026-DON602", _end("2026-05-17"), "don", "; Geneva date 2026-05-17"),
    # Stamped at Geneva midnight of 14 June 2019, the day the title prints; the UTC date (13 June)
    # opened the record of the press conference the day before it was held.
    (PRESS_CONFERENCE, _end("2019-06-14"), "ec_statement", "; Geneva date 2019-06-14"),
    # Two Emergency Committee statements share one UrlName; each is its own Record. The first is
    # stamped 2019-06-14T22:00Z, Geneva midnight of 15 June: a day late is the safe side.
    ("14-06-2019-" + EBOLA_EC, _end("2019-06-15"), "ec_statement", "; Geneva date 2019-06-15"),
    ("18-10-2019-" + EBOLA_EC, _end("2019-10-18"), "ec_statement", "#UrlName="),
    # The PHEIC declaration: captured on D under its URL of the time (news-room/detail), so the
    # end of D. Looked up under today's URL only, it opened 15 months late.
    (EBOLA_PHEIC, _end("2019-07-17"), "pheic_announcement",
     "first capture https://web.archive.org/web/20190717212243id_/https://www.who.int/news-room/detail/"),
    # The Ebola DRC end, stamped 2020-06-26T22:00Z (Geneva midnight of 27 June) but captured on
    # 26 June at 17:30 under news-room/detail: it was out on its UTC date, so the end of that day.
    (EBOLA_END, _end("2020-06-26"), "pheic_announcement",
     "first capture https://web.archive.org/web/20200626173041id_/https://www.who.int/news-room/detail/"),
    # The end of the mpox 2024 PHEIC, a speech captured on D.
    (BRIEFING, _end("2025-09-05"), "pheic_announcement",
     "first capture https://web.archive.org/web/20250905173038id_/"),
])
def test_the_sample_dates_each_item_by_its_rule(key: str, available_at: datetime, item_type: str,
                                                evidence: str) -> None:
    records = {record.logical_key: record for record in _run(_sample_selection()).records}
    record = records[key]
    assert record.available_at == available_at
    assert record.payload["item_type"] == item_type
    assert evidence in record.availability.reference


def test_the_sample_run_counts_the_duplicate_and_the_late_recreation() -> None:
    run = _run(_sample_selection())
    assert len(run.records) == 15 and not run.gaps
    assert "2020-DON286" not in {r.logical_key for r in run.records}
    assert run.manifest.counts.duplicate_copies == 1
    assert run.manifest.extras == {
        "recreated_not_on_display_day": ["2022-DON352"],
        "opened_after_display_day": ["06-july-2018-ebola-drc-en", "2019-DON169", "2019-DON176",
                                     "influenza-a(h1n2)-variant-virus-brazil"]}


def test_titles_filters_and_urls_are_what_the_pages_show() -> None:
    records = {record.logical_key: record.payload for record in _run(_sample_selection()).records}
    # TitleSuffix is not shown after an OverrideTitle (the h1 is the override alone).
    assert records["human-infection-with-avian-influenza-a(h10n3)-china"]["title"] == (
        "Human infection with avian influenza A(H10N3) – China")
    assert records["06-july-2018-ebola-drc-en"]["don_id"] is None
    assert records["influenza-a(h1n2)-variant-virus-brazil"]["don_id"] == "2020-DON286"
    assert {records[EBOLA_PHEIC]["news_type"], records[BRIEFING]["news_type"],
            records["2024-DON514"]["news_type"]} == {"News release", "Speech", None}
    assert records[EBOLA_PHEIC]["who_url"] == "https://www.who.int/news/item/" + EBOLA_PHEIC
    assert records[BRIEFING]["who_url"] == f"https://www.who.int/news-room/speeches/item/{BRIEFING}"
    assert records["2024-DON514"]["display_date"] == "2024-04-19"


def test_a_pheic_item_first_captured_after_the_next_day_opens_at_that_capture(tmp_path: Path) -> None:
    """Without the news-room/detail listing, the declaration's first capture is the news/item
    URL's of 2020-10-21: the item opens there and the run lists it."""
    write_sample(tmp_path)
    later = f"cdx/{EBOLA_PHEIC}/news-item.20190719-20201031.json"
    record_capture(tmp_path, later, LATER_LISTING_URL, LATER_LISTING,
                   captured_at=datetime(2026, 11, 13, 22, 28, 15, tzinfo=UTC),
                   content_type="application/json")
    selection = _sample_selection(drop="news-room-detail")
    selection["captures"].append({"route": "cdx", "filename": later, "key": EBOLA_PHEIC})
    run = _run(selection, tmp_path)
    record = {r.logical_key: r for r in run.records}[EBOLA_PHEIC]
    assert record.available_at == datetime(2020, 10, 21, 4, 7, 3, tzinfo=UTC)
    assert record.availability.basis == "exact_payload_capture"
    assert run.manifest.extras["pheic_opened_at_first_capture"] == [EBOLA_PHEIC]
    # With the listing of its URL of the time, the same item keeps the end of its day.
    selection["captures"] = _sample_selection()["captures"] + selection["captures"][-1:]
    record = {r.logical_key: r for r in _run(selection, tmp_path).records}[EBOLA_PHEIC]
    assert record.available_at == _end("2019-07-17")


@pytest.mark.parametrize(("stamp", "displayed", "shown"), [
    # Stamps of old pages' first copies in the backfill, with each notice's PublicationDateAndTime.
    ("2019-07-12 18:27:03", "2019-07-11T21:00:00Z", (datetime(2019, 7, 12, 18, 27, 3, tzinfo=UTC), False)),
    # 00:00:00 is a date, not a time: the printed date restates nothing, a later date counts as
    # its end (11-april-2019-ebola-drc-en, 2019-DON169, 2020-DON266).
    ("2019-04-12 00:00:00", "2019-04-11T00:00:00Z", (_end("2019-04-12"), True)),
    ("2019-05-09 00:00:00", "2019-05-09T00:00:00Z", None),
    ("2020-04-09 00:00:00", "2020-04-09T18:00:00Z", None),
])
def test_an_old_page_stamp_is_a_time_or_a_date(stamp: str, displayed: str,
                                               shown: tuple[datetime, bool] | None) -> None:
    assert stamp_time(stamp, {"PublicationDateAndTime": displayed}) == shown


def test_only_a_capture_of_the_items_own_url_dates_it() -> None:
    """Rows of the backfill's listings for the COVID-19 end (2023-05-05): the news-room/detail
    listing holds only a capture of ".../detail//05-05-2023-…" (a doubled slash), another URL the
    Archive files under the same key; it must not date the item. The news/item rows, written with
    %28 for "(" or with a trailing slash, are the page itself."""
    path = ("/05-05-2023-statement-on-the-fifteenth-meeting-of-the-international-health-regulations-"
            "(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic")
    item = {"UrlName": path[12:], "ItemDefaultUrl": path}
    doubled = CdxRow("20230505170726", "https://www.who.int/news-room/detail/" + path,
                     "ZP7DGE7B6X63D3CVUJYMVRRU3TJAOYKZ", "200", "21520")
    encoded = CdxRow("20230505135517", "https://www.who.int/news/item" + path.replace(
        "(", "%28").replace(")", "%29"), "4GABZD2XUAJM4M7Z5LC4IGGFMYOFPZYO", "200", "25274")
    slashed = CdxRow("20230505162145", f"https://www.who.int/news/item{path}/",
                     "6KF2H53OCEUM6DBOPOHECO5TMZIR4OHM", "200", "24412")
    assert _first_capture(page_urls("newsitems", item), [doubled]) is None
    assert _first_capture(page_urls("newsitems", item), [doubled, slashed]) == slashed
    assert _first_capture(page_urls("newsitems", item), [doubled, slashed, encoded]) == encoded


def test_a_pheic_item_with_no_capture_is_a_gap_not_a_record() -> None:
    """The rule keeps the end of D only with a capture on D or D+1: with none, no Record."""
    run = _run(_sample_selection(drop="news-room-detail"))
    assert EBOLA_PHEIC not in {record.logical_key for record in run.records}
    assert [(gap.locator, reason_code(gap.reason)) for gap in run.gaps] == [
        (EBOLA_PHEIC, "pheic_not_captured")]


def test_a_premigration_notice_with_no_evidence_is_a_gap() -> None:
    """Without its old page's listing (the only evidence of it), the 26 January 2017 notice has
    nothing that dates it: some notices went up days after the date they print."""
    selection = _sample_selection()
    selection["captures"] = [entry for entry in selection["captures"]
                             if entry.get("key") != "26-january-2017-mers-saudi-arabia-en"]
    run = _run(selection)
    assert "26-january-2017-mers-saudi-arabia-en" not in {r.logical_key for r in run.records}
    assert [(gap.locator, reason_code(gap.reason)) for gap in run.gaps] == [
        ("26-january-2017-mers-saudi-arabia-en", "not_captured")]


def test_a_missing_listing_is_a_gap() -> None:
    selection = _sample_selection()
    selection["captures"].append({"route": "don", "filename": "don/names-1-page-0.json"})
    run = _run(selection)
    assert [(gap.locator, reason_code(gap.reason)) for gap in run.gaps] == [
        ("don/names-1-page-0.json", "missing_file")]


def test_the_committed_sample_is_the_sample_selection() -> None:
    """samples/who-don came from SAMPLE, and its Wayback listings of WHO's pages are only those
    the rule reads: the lag-1 and the two re-created notices, every URL of the three PHEIC items,
    and the old pages of the pre-migration notices (the old site's listing pages aside)."""
    committed = json.loads((SAMPLE_DIR / "selection.json").read_text())
    assert {k: v for k, v in committed.items() if k != "captures"} == checked_selection(SAMPLE)
    listed = sorted((entry["key"], entry["filename"].rsplit("/", 1)[1].split(".")[0])
                    for entry in committed["captures"] if entry["route"] == "cdx")
    assert listed == sorted([
        (EBOLA_PHEIC, "news-item"), (EBOLA_PHEIC, "news-room-detail"),
        ("06-july-2018-ebola-drc-en", "csr-don-06-july-2018-ebola-drc-en"),
        ("2019-DON169", "csr-don-09-may-2019-ebola-drc-en"),
        ("2019-DON176", "csr-don-11-july-2019-ebola-drc-en"),
        ("2020-DON286", "csr-don-09-jul-2020-influenza-a-brazil-en"),
        ("influenza-a(h1n2)-variant-virus-brazil", "csr-don-09-jul-2020-influenza-a-brazil-en"),
        ("2022-DON352", "emergencies-disease-outbreak-news-item"),
        ("2024-DON514", "emergencies-disease-outbreak-news-item"),
        ("2026-DON602", "emergencies-disease-outbreak-news-item"),
        (EBOLA_END, "news-item"), (EBOLA_END, "news-room-detail"),
        ("26-january-2017-mers-saudi-arabia-en", "csr-don-26-january-2017-mers-saudi-arabia-en"),
        (BRIEFING, "dg-speeches-detail"), (BRIEFING, "director-general-speeches-detail"),
        (BRIEFING, "news-room-speeches-item"),
    ])


def test_the_backfill_names_every_pheic_start_and_end_and_fetches_it() -> None:
    checked = checked_selection(BACKFILL)    # raises when a PHEIC name is in neither fetched list
    assert set(PHEIC_IN_WINDOW.values()) <= set(checked["pheic_url_names"])
    assert "don_url_names" not in checked           # every notice displayed in the window


def test_backfill_listing_requests_stay_under_the_length_who_answers() -> None:
    """WHO answered a 8,154-character listing URL and refused a 10,985-character one (HTTP 414):
    the 82 news UrlNames go in chunks."""
    checked = checked_selection(BACKFILL)
    for route, key in (("newsitems", "news_url_names"), ("speeches", "speech_url_names")):
        chunks = name_chunks(checked[key])
        assert [name for chunk in chunks for name in chunk] == checked[key]
        assert all(len(listing_url(route, checked, chunk, 0)) <= 8154 for chunk in chunks)
