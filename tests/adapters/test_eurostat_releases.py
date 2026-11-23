"""Eurostat euro-indicator releases and HICP first prints, on the real sample in
samples/eurostat-releases (four releases, HICP 2025-12 and 2026-01, Eurostat's originals of
both overwritten finals, a Wayback first version), and on real material for what the sample
cannot show: the dataset's answers for 2017-03, 2017-11 and 2018-04 and the tables of six real
release PDFs (tests/adapters/eurostat_releases/, the tables only: the PDFs name press-office
staff), turned into small PDFs here; plus a re-uploaded GDP release with stand-in PDFs."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters._eurostat.feed import gdp_estimate, headline_rate, parse_feed
from worldreset.adapters.capture import record_capture
from worldreset.adapters.eurostat_releases.adapter import EurostatReleasesAdapter
from worldreset.adapters.eurostat_releases.originals import described_updates
from worldreset.adapters.eurostat_releases.printed_cells import pdf_cells, table_cells
from worldreset.adapters.eurostat_releases.release_page import corrigendum_time, html_release
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "eurostat-releases"
FIXTURES = Path(__file__).resolve().parent / "eurostat_releases"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample, as acquire.py captured it."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((raw_root / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    return list(EurostatReleasesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> AdapterRun:
    root = tmp_path_factory.mktemp("eurostat-releases")
    return EurostatReleasesAdapter(root, write_sample(root)).run(run_id="sample")


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def _versions(run: AdapterRun, key: str) -> list[tuple[str, datetime, tuple]]:
    """(version, available_at, (y/y, m/m, index)) of one row, in time order."""
    return sorted((r.vintage_key, r.available_at, (r.payload["annual_rate"], r.payload["monthly_rate"],
                                                   r.payload["index"]))
                  for r in run.records if r.logical_key == key)


def test_the_sample_runs_without_gaps(run: AdapterRun) -> None:
    assert (len(run.records), run.gaps) == (1284, ())


@pytest.mark.parametrize(("key", "expected"), [
    # Eurostat's original of 17 January holds what the 19 January final printed; the dataset
    # was overwritten on 6 February ("wrongly updated"), which opens at the end of that day.
    # The December flash printed only what the dataset holds: its rows are the release's copy.
    ("hicp:CP00:EA:2025-12", [("FIN", "2026-01-19T10:00:00Z", (1.9, 0.2, 129.54)),
                              ("FIN-corrected-2026-02-06", "2026-02-06T22:59:59.999999Z", (2.0, 0.2, 129.56)),
                              ("FLS", "2026-01-07T10:00:00Z", (2.0, 0.2, 129.56))]),
    ("hicp:TOT_X_NRG:EA:2025-12", [("FIN", "2026-01-19T10:00:00Z", (2.3, 0.3, 127.38)),
                                   ("FIN-corrected-2026-02-06", "2026-02-06T22:59:59.999999Z", (2.4, 0.3, 127.41)),
                                   ("FLS", "2026-01-07T10:00:00Z", (2.4, 0.3, 127.4))]),
    ("hicp:CP00:NL:2025-12", [("FIN", "2026-01-19T10:00:00Z", (2.5, 0.2, 136.23)),
                              ("FIN-corrected-2026-02-06", "2026-02-06T22:59:59.999999Z", (2.7, 0.5, 136.58)),
                              ("FLS", "2026-01-07T10:00:00Z", (2.5, 0.2, 136.23))]),
    # January 2026's final as loaded for 25 February, overwritten on 3 March; Kosovo was not in
    # the original at all. Its flash printed Austria's rates; the index waits for the page that
    # agrees with the dataset, the corrigendum of 5 February 11:00.
    ("hicp:CP00:AT:2026-01", [("FIN", "2026-02-25T10:00:00Z", (2.0, -0.8, 100.65)),
                              ("FIN-corrected-2026-03-03", "2026-03-03T22:59:59.999999Z", (2.1, -0.8, 100.68)),
                              ("FLS", "2026-02-04T10:00:00Z", (2.0, -0.8, None)),
                              ("FLS-corrected-2026-02-05", "2026-02-05T10:00:00Z", (2.0, -0.8, 100.64))]),
    ("hicp:CP00:XK:2026-01", [("FIN-corrected-2026-03-03", "2026-03-03T22:59:59.999999Z", (5.8, 1.2, 103.43))]),
    # The 2026-01 flash as the Wayback copy of 2026-02-04 10:24 UTC shows it (4.4%, 1.7%); the
    # corrigendum of 5 February 11:00 (4.2%, 1.6%).
    ("hicp:FOOD_NP:EA:2026-01", [("FIN", "2026-02-25T10:00:00Z", (4.2, 1.5, 102.62)),
                                 ("FLS", "2026-02-04T10:00:00Z", (4.4, 1.7, None)),
                                 ("FLS-corrected-2026-02-05", "2026-02-05T10:00:00Z", (4.2, 1.6, 102.67))]),
])
def test_first_prints_and_dated_corrections(run: AdapterRun, key: str, expected: list) -> None:
    assert _versions(run, key) == sorted((version, _at(at), values) for version, at, values in expected)


def test_every_cell_the_overwrite_changed_opens_late(run: AdapterRun) -> None:
    """B1 and B2: not one hand-listed cell; every cell where the dataset differs from the
    original opens at the update day: 2025-12, 15 y/y, 17 m/m and 35 index cells; 2026-01, 2 y/y,
    8 m/m and 52 index cells and the 30 of Kosovo, which the original did not hold."""
    changed: dict[str, int] = {}
    rows = {(r.logical_key, r.vintage_key): r.payload for r in run.records if r.payload_kind == "hicp"}
    for (key, version), later in rows.items():
        if version.startswith("FIN-corrected-"):
            first = rows.get((key, "FIN"), {})
            cells = sum(first.get(column) != later[column] for column in ("annual_rate", "monthly_rate", "index"))
            changed[later["month"]] = changed.get(later["month"], 0) + cells
    assert changed == {"2025-12": 67, "2026-01": 92}


def test_a_flash_contradicted_by_the_dataset_opens_only_what_it_printed(run: AdapterRun) -> None:
    """The 2026-01 flash as first published prints 4.4% where the dataset holds the corrected
    4.2%: on 4 February only its printed cells open; the dataset's rows (the euro area's fixed
    composition EA21, the countries' aggregates, every index) wait for the corrigendum page of
    5 February 11:00, whose tables all agree with the dataset. EA21 opened its corrected 0.8 on
    4 February before."""
    flash = [r for r in run.records if r.payload["release"] == "FLS" and r.payload.get("month") == "2026-01"]
    first = [r for r in flash if r.vintage_key == "FLS"]
    assert {r.available_at for r in first} == {_at("2026-02-04T10:00:00Z")}
    assert {r.payload["proof"] for r in first} == {"printed"} and len(first) == 30
    assert {r.payload["geo"] for r in first} == {"EA", "BE", "BG", "DE", "IE", "EL", "ES", "FR", "HR", "IT",
                                                 "CY", "LV", "LT", "LU", "MT", "NL", "AT", "PT", "SI", "SK", "FI"}
    assert _versions(run, "hicp:FOOD:EA21:2026-01")[1:] == [
        ("FLS-corrected-2026-02-05", _at("2026-02-05T10:00:00Z"), (2.7, 0.8, 101.39))]
    later = [r for r in flash if r.vintage_key == "FLS-corrected-2026-02-05"]
    assert len(later) == 230 and {r.payload["proof"] for r in later} == {"corrected"}


def test_the_index_follows_the_base_each_release_prints(run: AdapterRun) -> None:
    flash = next(r.payload for r in run.records
                 if r.record_id == "eurostat-releases:hicp:CP00:EA:2026-01:FLS-corrected-2026-02-05")
    assert (flash["index"], flash["index_base"], flash["dataset"]) == (100.08, "2025=100", "prc_hicp_fpd")
    december = next(r.payload for r in run.records if r.record_id == "eurostat-releases:hicp:CP00:EA:2025-12:FLS")
    assert (december["index_base"], december["dataset"], december["proof"]) == ("2015=100", "prc_hicp_fp",
                                                                                 "month_agrees")


def test_a_release_opens_without_text_added_by_its_corrigendum(run: AdapterRun) -> None:
    """B3: the first version is the Wayback copy taken before the correction; today's page,
    with its Corrigendum box and corrected table, opens at the time the box states."""
    versions = {r.vintage_key: r for r in run.records if r.logical_key == "release:2-04022026-ap"}
    first, later = versions["wayback-page"], versions["corrigendum-2026-02-05"]
    assert (first.available_at, later.available_at) == (_at("2026-02-04T10:00:00Z"), _at("2026-02-05T10:00:00Z"))
    assert "orrigendum" not in first.payload["text"] and "| unprocessed food | 51.3e |" in first.payload["text"]
    assert "| 4.4e | 1.7e" in first.payload["text"] and "| 4.2er | 1.6er" in later.payload["text"]
    assert later.payload["text"].startswith("Euro area annual inflation down to 1.7%\n\nCorrigendum: In absolute")


def test_the_feed_marker_is_split_off_the_summary() -> None:
    entry = next(entry for entry in parse_feed((SAMPLE / "feed/page-1.xml").read_bytes())
                 if entry.code == "2-04022026-ap")
    assert entry.corrigendum == date(2026, 2, 5) and entry.summary.startswith("As of 4 February 2026")


@pytest.mark.parametrize(("box", "day", "opens"), [
    ("An initial inconsistency ... has been corrected the 29 January 2025 at 18:00 PM.",
     date(2025, 1, 29), "2025-01-29T17:00:00Z"),
    ("(5 March 2025, 16:00) The numbers in the third paragraph ...", date(2025, 3, 5), "2025-03-05T15:00:00Z"),
    ("... The update was done on 4 March at 6:00 PM and changes are flagged as revised (rr) in table 1.",
     date(2026, 3, 4), "2026-03-04T17:00:00Z"),
    ("... The update was done on 5 February 2026 at 11:00 AM and necessary due to a processing error.",
     date(2026, 2, 5), "2026-02-05T10:00:00Z"),
    ("A box that names no time", date(2026, 2, 5), "2026-02-05T22:59:59.999999Z"),
])
def test_a_corrigendum_opens_at_the_time_its_box_states(box: str, day: date, opens: str) -> None:
    """The four corrigendum boxes of 2025-2026, as written on their pages."""
    assert corrigendum_time(box, day) == _at(opens)


def test_a_pdf_uploaded_after_publication_opens_at_its_upload_time(tmp_path: Path) -> None:
    """2-08122020-ap (GDP, 2020Q3), re-uploaded 2020-12-17T08:03:43.941Z (its URL's t=): today's
    PDF opens then, and the Archive's copy of 2020-12-08 10:04 UTC is the first version, at
    publication. The captures are written here, not in samples/: every PDF-era release names
    press-office staff in its contact box, and the sample holds no personal data. The page, the
    URLs, the times and the CDX listing are the real ones; the two PDFs are small stand-ins whose
    contact box holds placeholders, which the Adapter must cut."""
    run = EurostatReleasesAdapter(tmp_path, _reupload_captures(tmp_path)).run(run_id="t")
    versions = {r.vintage_key: r for r in run.records}
    first, later = versions["wayback-pdf"], versions["pdf-reupload"]
    assert (first.available_at, later.available_at) == (_at("2020-12-08T10:00:00Z"),
                                                        _at("2020-12-17T08:03:43.941Z"))
    assert first.provenance["url"].startswith("https://web.archive.org/web/20201208100414id_/")
    assert "as published on 8 December" in first.payload["text"]
    assert "as re-uploaded on 17 December" in later.payload["text"]
    assert (first.payload["release"], later.availability.basis) == ("t+65", "direct_public_time")
    # The press office's contact box names staff; no Record carries it.
    assert not [r for r in run.records if "PLACEHOLDER" in r.payload["text"] or "Tel:" in r.payload["text"]]
    assert not run.gaps


PDF_URL = ("https://ec.europa.eu/eurostat/documents/2995521/10662330/2-08122020-AP-EN.pdf/"
           "1795cf84-4c30-9bae-33b0-b8a1755925c4")
LISTING = ('[["timestamp","original","digest","statuscode","length"],\n'
           f'["20201208100414","{PDF_URL}","3VNSVGDIJ6XLZ4IAPEBRSSAJ36RL56WX","200","444560"]]')
CONTACTS = ["Eurostat Press Office", "PLACEHOLDER NAME", "Tel: +352-0000 0000",
            "eurostat-pressoffice@ec.europa.eu", "Media requests: eurostat-mediasupport@ec.europa.eu"]


def _reupload_captures(raw_root: Path, last_modified: str = "Tue, 08 Dec 2020 08:51:04 GMT") -> dict[str, Any]:
    code, title = "2-08122020-ap", "GDP up by 12.5% and employment up by 1.0% in the euro area"
    feed = ('<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
            f'<title>{title}</title><link rel="alternate" href="https://ec.europa.eu/eurostat/product?code={code}"/>'
            "<published>2020-12-08T10:00:00Z</published><summary>...</summary></entry></feed>")
    record_capture(raw_root, "feed/page-2.xml", FEED_URL, feed.encode(), captured_at=CAPTURED)
    record_capture(raw_root, f"pages/{code}.html", f"https://ec.europa.eu/eurostat/product?code={code}",
                   f'<html><body><h3>Electronic format</h3><a href="{PDF_URL[22:]}?t=1608192223941">'
                   "Download publication (EN)</a></body></html>".encode(), captured_at=CAPTURED)
    record_capture(raw_root, "pdf/2-08122020-AP-EN.pdf", f"{PDF_URL}?t=1608192223941",
                   _pdf([title, "as re-uploaded on 17 December 2020", *CONTACTS]), captured_at=CAPTURED)
    record_capture(raw_root, f"wayback/cdx/{code}-0.json", "https://web.archive.org/cdx/search/cdx?url=pdf",
                   LISTING.encode(), captured_at=CAPTURED)
    copy = "wayback/20201208100414/2-08122020-AP-EN.pdf"
    served = f"https://web.archive.org/web/20201208100414id_/{PDF_URL}"
    record_capture(raw_root, copy, served, _pdf([title, "as published on 8 December 2020", *CONTACTS]),
                   captured_at=CAPTURED)
    # The real copy's headers: the origin's Last-Modified (08:51 UTC) precedes publication.
    record_capture(raw_root, f"{copy}.headers.json", served,
                   json.dumps({"content-type": "application/pdf",
                               "x-archive-orig-last-modified": last_modified}).encode(), captured_at=CAPTURED)
    return {"feed_pages": [2], "start_day": "2020-12-08", "end_day": "2020-12-08", "documents": True,
            "copies": {code: copy}}


@pytest.mark.parametrize("last_modified", ["Tue, 08 Dec 2020 10:30:00 GMT", None])
def test_a_wayback_pdf_not_shown_to_predate_publication_is_not_the_first_version(
        tmp_path: Path, last_modified: str | None) -> None:
    """A copy whose origin file was modified after publication (here 10:30 UTC, the release at
    10:00), or that carries no Last-Modified, is not the file as published: a Gap, and the feed's
    text is the first version."""
    run = EurostatReleasesAdapter(tmp_path, _reupload_captures(tmp_path, last_modified)).run(run_id="t")
    assert sorted(r.vintage_key for r in run.records) == ["feed", "pdf-reupload"]
    assert [gap.reason for gap in run.gaps] == ["wayback_copy_unusable:ValueError"]


def test_a_month_the_description_says_was_overwritten_needs_its_original(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    selection["originals"] = [item for item in selection["originals"] if item["month"] != "2025-12"]
    with pytest.raises(ValueError, match="2025-12: described update 2026-02-06, originals"):
        EurostatReleasesAdapter(tmp_path, selection).run(run_id="t")


def test_titles_print_a_rate_and_gdp_releases_are_typed() -> None:
    assert headline_rate("Euro area annual inflation expected to be 1.4%") == 1.4       # 2019-01 flash
    with pytest.raises(ValueError):
        headline_rate("Euro area annual inflation")
    # The 2020-Q2 preliminary flash, which a "^GDP" rule missed.
    assert gdp_estimate("Preliminary flash estimate for the second quarter of 2020: GDP down by 12.1% "
                        "in the euro area", date(2020, 7, 31)) == "t+30"
    assert gdp_estimate("Government debt at 87.8% of GDP in euro area", date(2026, 4, 22)) is None


# Small captures from real material, for what the sample does not hold ----------------------

CAPTURED = datetime(2026, 11, 13, tzinfo=UTC)
FEED_URL = "https://ec.europa.eu/eurostat/news/euro-indicators?p_p_resource_id=atom&pageNumber=4"
DOCUMENTS = "https://ec.europa.eu/eurostat/documents/2995521"
# The releases of 2017-03, 2017-11 and 2018-04 as the feed lists them, and their EN PDFs (the
# real URLs, with their t=; the tables in tests/adapters/eurostat_releases/).
RELEASES = {
    "2-31032017-ap": ("Euro area annual inflation down to 1.5%", "2017-03-31T09:00:00Z",
                      "7963039/2-31032017-AP-EN.pdf/78496d06-6fc6-4bff-bc18-a032e2d02992?t=1490943782000"),
    "2-19042017-ap": ("Annual inflation down to 1.5% in the euro area", "2017-04-19T09:00:00Z",
                      "7990219/2-19042017-AP-EN.pdf/766b58c5-7311-4dda-a5d4-b71cb7222648?t=1492586793000"),
    "2-17052017-ap": ("Annual inflation up to 1.9% in the euro area", "2017-05-17T09:00:00Z",
                      "8022798/2-17052017-AP-EN.pdf/c39a1ded-53a3-42a7-94d9-17baf3a08a74?t=1495008819000"),
    "2-30112017-ap": ("Euro area annual inflation up to 1.5%", "2017-11-30T10:00:00Z",
                      "8491593/2-30112017-AP-EN.pdf/8c49e80f-d813-4600-b991-d6969ac5754c?t=1512029376000"),
    "2-18122017-ap": ("Annual inflation up to 1.5% in the euro area", "2017-12-18T10:00:00Z",
                      "8542273/2-18122017-AP-EN.pdf/9d4c15d8-06e6-4e62-9007-75f6a6d175db?t=1513581776000"),
    # Re-uploaded at 14:27:59 UTC the same day, with no Archive copy from before: no table of the
    # release as first published can be read.
    "2-16052018-ap": ("Annual inflation down to 1.2% in the euro area", "2018-05-16T09:00:00Z",
                      "8895094/2-16052018-AP-EN.pdf/607b98f6-e1f2-4c8a-8f87-df55bc895ae4?t=1526480879000"),
    "2-03052018-bp": ("Euro area annual inflation down to 1.2%", "2018-05-03T09:00:00Z", None),
    "2-03052019-ap": ("Euro area annual inflation up to 1.7%", "2019-05-03T09:00:00Z", None),
    "2-17052019-ap": ("Annual inflation up to 1.7% in the euro area", "2019-05-17T09:00:00Z",
                      "9793727/2-17052019-AP-EN.pdf/8c1dbecb-4e0a-47ed-bda6-26f8cd647d10?t=1558013131000"),
    "2-31102022-ap": ("Euro area annual inflation up to 10.7%", "2022-10-31T10:00:00Z",
                      "15131964/2-31102022-AP-EN.pdf/9a37ec66-2f69-5b3c-a791-662cec2f439b?t=1666964020949"),
    "2-17112022-ap": ("Annual inflation up to 10.6% in the euro area", "2022-11-17T10:00:00Z",
                      "15265521/2-17112022-AP-EN.pdf/b6953137-786e-ed9c-5ee2-6812c0f8f07f?t=1668599256161"),
    "2-01122020-ap": ("Euro area annual inflation stable at -0.3%", "2020-12-01T10:00:00Z", None),
    "2-17122020-ap": ("Annual inflation stable at -0.3% in the euro area", "2020-12-17T10:00:00Z",
                      "10662405/2-17122020-AP-EN.pdf/7ba6ca2b-9c05-e756-4722-5e944d43bd82?t=1608152615254"),
}


def _real_releases(raw_root: Path, codes: list[str], months: list[str],
                   edit: Any = lambda text: text) -> dict[str, Any]:
    """Feed entries, PDF-era pages and PDFs of ``codes`` (a release without a PDF has no page:
    a Gap, its title only; ``edit`` changes the tables' text first), the dataset's real answers
    for ``months``; the selection."""
    entries = "".join(f'<entry><title>{RELEASES[code][0]}</title><link rel="alternate" '
                      f'href="https://ec.europa.eu/eurostat/product?code={code}"/>'
                      f"<published>{RELEASES[code][1]}</published><summary>...</summary></entry>"
                      for code in codes)
    record_capture(raw_root, "feed/page-3.xml", FEED_URL, ('<?xml version="1.0" encoding="UTF-8"?>\n<feed '
                   f'xmlns="http://www.w3.org/2005/Atom">{entries}</feed>').encode(), captured_at=CAPTURED)
    for code in codes:
        path = RELEASES[code][2]
        if path is None:
            continue
        url = f"{DOCUMENTS}/{path}"
        record_capture(raw_root, f"pages/{code}.html", f"https://ec.europa.eu/eurostat/product?code={code}",
                       f'<html><body><a href="{url[22:]}">Download publication (EN)</a></body></html>'.encode(),
                       captured_at=CAPTURED)
        lines = edit(_tables(code)).split("\n")
        record_capture(raw_root, f"pdf/{code.upper()}-EN.pdf", url, _pdf(lines), captured_at=CAPTURED)
    for month in months:
        record_capture(raw_root, f"hicp/prc_hicp_fp-{month}.json", f"https://ec.europa.eu/api/{month}",
                       (FIXTURES / f"prc_hicp_fp-{month}.json").read_bytes(), captured_at=CAPTURED)
    days = sorted(RELEASES[code][1][:10] for code in codes)
    return {"feed_pages": [3], "start_day": days[0], "end_day": days[-1], "codes": codes,
            "documents": True, "hicp": months, "copies": {}}


def test_a_final_whose_tables_contradict_the_dataset_opens_only_what_it_printed(tmp_path: Path) -> None:
    """The 2017 finals print other values than prc_hicp_fp holds for some countries: Austria's
    March y/y was printed 2.2 on 2017-04-19 and "2.1r" by the next final on 2017-05-17; the
    dataset's 2.1 opened on 2017-04-19, 28 days early. Germany's November m/m was printed 0.3;
    the dataset's -0.7 opened at the release. Now only printed cells open, a later print revises
    what it prints, and the rest of those months is a Gap."""
    codes = ["2-31032017-ap", "2-19042017-ap", "2-17052017-ap", "2-30112017-ap", "2-18122017-ap"]
    run = EurostatReleasesAdapter(tmp_path, _real_releases(tmp_path, codes, ["2017-03", "2017-11"])).run(run_id="t")
    assert [(version, at, values) for version, at, values in _versions(run, "hicp:CP00:AT:2017-03")] == [
        ("FIN", _at("2017-04-19T09:00:00Z"), (2.2, 0.9, None)),
        # The revision changes the y/y it reprints; the printed m/m stays.
        ("FIN-revised-2017-05-17", _at("2017-05-17T09:00:00Z"), (2.1, 0.9, None))]
    assert _versions(run, "hicp:CP00:DE:2017-11") == [
        ("FIN", _at("2017-12-18T10:00:00Z"), (1.8, 0.3, None)),
        # The flash's table (the euro area's ten) agrees with the dataset: its rows are its copy.
        ("FLS", _at("2017-11-30T10:00:00Z"), (1.8, None, None))]
    assert not _versions(run, "hicp:FOOD:AT:2017-03")              # printed nowhere: a Gap
    reasons = [gap.reason for gap in run.gaps]
    assert "dataset_value_undated:FIN:AT:CP00:RCH_M=0.8" in reasons
    assert "dataset_value_undated:FIN:DE:CP00:RCH_M=-0.7" in reasons
    assert [reason.split(":")[:2] for reason in reasons if reason.startswith("dataset_cells_unproven")] == [
        ["dataset_cells_unproven", "FIN"], ["dataset_cells_unproven", "FIN"]]
    # The 2017 flashes print the euro area's ten y/y; the dataset holds no flash before 2017-08.
    march = {r.payload["coicop"]: r.payload["annual_rate"] for r in run.records
             if r.vintage_key == "FLS" and r.payload["month"] == "2017-03"}
    assert (len(march), march["NRG"]) == (10, 7.3)


def test_an_area_printed_as_not_available_opens_none_of_its_rows(tmp_path: Path) -> None:
    """The April 2019 final prints the United Kingdom as ":" ("not available in time for
    publication"; ONS published on 2019-05-22), and the dataset, filled later, holds the UK's
    April. The UK's rows opened at the release, 5 days early. Now an area printed absent opens
    none of its rows and is left out of the agreement test: every other cell agrees, so the rest
    of the month is the release's copy, but for the aggregates that include the UK."""
    run = EurostatReleasesAdapter(tmp_path, _real_releases(tmp_path, ["2-03052019-ap", "2-17052019-ap"],
                                                           ["2019-04"])).run(run_id="t")
    assert not [r for r in run.records if r.payload_kind == "hicp" and r.payload["geo"] == "UK"]
    euro_area = [r for r in run.records if r.record_id == "eurostat-releases:hicp:CP00:EA:2019-04:FIN"]
    assert [(r.available_at, r.payload["proof"], r.payload["index"]) for r in euro_area] == [
        (_at("2019-05-17T09:00:00Z"), "month_agrees", 105.1)]
    # The EU's figures were estimated without the UK, so the EU, EU28 and EEA open only what the
    # release prints (the EU's all-items rates); a euro area aggregate, which excludes the UK,
    # still opens as the release's copy.
    assert _versions(run, "hicp:CP00:EU:2019-04") == [("FIN", _at("2019-05-17T09:00:00Z"), (1.9, 0.7, None))]
    assert not [r for r in run.records if r.payload_kind == "hicp" and r.payload["geo"] in ("EU28", "EEA")]
    assert not _versions(run, "hicp:FOOD:EU:2019-04")
    assert [proof for proof in (r.payload["proof"] for r in run.records
                                if r.record_id == "eurostat-releases:hicp:FOOD:EA:2019-04:FIN")] == ["month_agrees"]
    # The UK's 30 cells, and the EU's 28 unprinted, EU28's and EEA's 30 each.
    assert "dataset_cells_unproven:FIN:118 cells" in [gap.reason for gap in run.gaps]


@pytest.mark.parametrize(("edit", "read"), [
    (lambda text: text, True),            # the 2020-11 final lists the UK through the transition
    (lambda text: text.replace("Malta 1.3", "Maltese 1.3"), False),       # an area nobody knows
    (lambda text: "\n".join(line for line in text.split("\n") if not line.startswith("Malta")), False),
    (lambda text: text.replace("Switzerland", "Montenegro 0.1 0.1 0.1 0.1 0.1 0.1 0.1 0.1\nSwitzerland"),
     False),                              # a country the finals of the period do not list
    (lambda text: text.replace("measured by the HICP", "by country"), False),   # no areas table read
])
def test_a_final_lists_exactly_the_countries_of_its_period(tmp_path: Path, edit: Any, read: bool) -> None:
    """A final's areas table must list the countries of its period, or it is not read and the
    release opens only its title: a row lost to the text layer, or a table not recognised, would
    otherwise leave agreement judged without those areas."""
    run = EurostatReleasesAdapter(tmp_path, _real_releases(tmp_path, ["2-01122020-ap", "2-17122020-ap"],
                                                           ["2020-11"], edit)).run(run_id="t")
    unread = [gap.reason for gap in run.gaps if gap.reason.startswith("release_table_unread")]
    assert (not unread) == read
    proofs = {r.payload["proof"] for r in run.records if r.payload_kind == "hicp" and r.payload["release"] == "FIN"}
    assert proofs == ({"month_agrees"} if read else {"title_only"})


def test_a_pdf_flash_with_a_member_state_table_is_read(tmp_path: Path) -> None:
    """The flashes of 2022 print the member states in a table without a euro area row (the euro
    area is in the aggregates table); it was refused and the flash opened only its title."""
    run = EurostatReleasesAdapter(tmp_path, _real_releases(tmp_path, ["2-31102022-ap", "2-17112022-ap"],
                                                           ["2022-10"])).run(run_id="t")
    assert not [gap for gap in run.gaps if gap.reason.startswith("release_table_unread")]
    flash = {r.payload["geo"]: r for r in run.records if r.vintage_key == "FLS" and r.payload["coicop"] == "CP00"}
    assert (flash["DE"].payload["annual_rate"], flash["DE"].available_at) == (11.6, _at("2022-10-31T10:00:00Z"))


def test_a_later_vintage_final_never_opens_through_agreement(tmp_path: Path) -> None:
    """prc_hicp_fp is a later vintage for the finals up to 2019-02: a month whose printed cells
    happened to round alike would open revised cells the release never printed. Here the 2017-03
    answer is made to agree with every cell 2-19042017-ap prints; still only the printed cells
    open, and Austria's food row and every index stay closed."""
    codes = ["2-31032017-ap", "2-19042017-ap"]
    selection = _real_releases(tmp_path, codes, [])
    answer = json.loads((FIXTURES / "prc_hicp_fp-2017-03.json").read_text())
    for (geo, coicop, unit, month), (value, _) in pdf_cells(_tables("2-19042017-ap")).items():
        if month == "2017-03" and value is not None:
            _set_cell(answer, {"unit": unit, "coicop": coicop, "release": "FIN", "geo": geo}, value)
    record_capture(tmp_path, "hicp/prc_hicp_fp-2017-03.json", "https://ec.europa.eu/api/2017-03",
                   json.dumps(answer).encode(), captured_at=CAPTURED)
    run = EurostatReleasesAdapter(tmp_path, {**selection, "hicp": ["2017-03"]}).run(run_id="t")
    final = [r for r in run.records if r.payload_kind == "hicp" and r.payload["release"] == "FIN"]
    assert {r.payload["proof"] for r in final} == {"printed"}
    assert not [r for r in final if r.payload["index"] is not None]
    assert not _versions(run, "hicp:FOOD:AT:2017-03")
    assert _versions(run, "hicp:CP00:AT:2017-03") == [("FIN", _at("2017-04-19T09:00:00Z"), (2.2, 0.9, None))]


def _set_cell(answer: dict[str, Any], codes: dict[str, str], value: float) -> None:
    """Write ``value`` into a JSON-stat answer's cell named by its dimension codes."""
    flat = 0
    for name, size in zip(answer["id"], answer["size"], strict=True):
        index = answer["dimension"][name]["category"]["index"]
        flat = flat * size + (index[codes[name]] if name in codes else 0)
    answer["value"][str(flat)] = value


def test_a_release_with_no_table_opens_only_its_title(tmp_path: Path) -> None:
    """2-16052018-ap was re-uploaded at 14:27:59 UTC on its own day and the Archive holds no copy
    from before: no table of the release as first published is read. At 09:00 only the rate its
    title states opens (and the dataset's m/m 0.4 did); at 14:27:59 the re-uploaded PDF's printed
    cells (m/m 0.3, Germany -0.1). Its flash, 2-03052018-bp, has no page: its title only."""
    codes = ["2-03052018-bp", "2-16052018-ap"]
    selection = _real_releases(tmp_path, codes, ["2018-04"])
    record_capture(tmp_path, "wayback/cdx/2-16052018-ap-0.json", "https://web.archive.org/cdx/search/cdx?url=pdf",
                   b"[]", captured_at=CAPTURED)
    run = EurostatReleasesAdapter(tmp_path, selection).run(run_id="t")
    final = [r for r in run.records if r.payload_kind == "hicp" and r.payload["release"] == "FIN"]
    assert {(r.logical_key, r.payload["proof"]) for r in final if r.available_at == _at("2018-05-16T09:00:00Z")} == \
        {("hicp:CP00:EA:2018-04", "title_only")}
    assert _versions(run, "hicp:CP00:EA:2018-04")[0] == ("FIN", _at("2018-05-16T09:00:00Z"), (1.2, None, None))
    assert ("FIN-printed-2018-05-16", _at("2018-05-16T14:27:59Z"), (1.4, -0.1, None)) in \
        _versions(run, "hicp:CP00:DE:2018-04")
    assert {r.payload["monthly_rate"] for r in final if r.logical_key == "hicp:CP00:EA:2018-04"} == {None, 0.3}
    reasons = [gap.reason for gap in run.gaps]
    assert any(reason.startswith("no_table_read:FLS:") for reason in reasons)
    assert "page_unavailable:FileNotFoundError" in reasons


def test_a_selection_must_read_every_release_of_its_months(tmp_path: Path) -> None:
    """Rows of a release whose own text is not read would open on the dataset's word."""
    selection = _real_releases(tmp_path, ["2-31032017-ap", "2-19042017-ap"], ["2017-03"])
    with pytest.raises(ValueError, match="2017-03 FIN: its release 2-19042017-ap is not among"):
        EurostatReleasesAdapter(tmp_path, {**selection, "codes": ["2-31032017-ap"]}).run(run_id="t")
    with pytest.raises(ValueError, match="2017-03 FLS"):
        EurostatReleasesAdapter(tmp_path, {**selection, "documents": False}).run(run_id="t")


def _tables(code: str) -> str:
    return "\n".join(line for line in (FIXTURES / f"tables-{code}.txt").read_text().split("\n")
                     if not line.startswith("#"))


def test_a_pdf_gives_every_cell_of_both_tables() -> None:
    cells = pdf_cells(_tables("2-19042017-ap"))
    march = {key[:3]: value for key, value in cells.items() if key[3] == "2017-03"}
    assert len(march) == 84                       # 32 areas and 10 aggregates, y/y and m/m
    assert (march[("AT", "CP00", "RCH_A")], march[("AT", "CP00", "RCH_M")]) == ((2.2, ""), (0.9, ""))
    assert march[("EA", "NRG", "RCH_A")] == (7.4, "")
    # Earlier months are printed too, with their revision marks.
    assert cells[("EU", "CP00", "RCH_A", "2017-02")] == (2.0, "r")
    assert cells[("AT", "CP00", "RCH_A", "2017-03")] == (2.2, "")
    assert pdf_cells(_tables("2-17052017-ap"))[("AT", "CP00", "RCH_A", "2017-03")] == (2.1, "r")
    # The flashes of 2017 print the euro area's ten y/y only.
    assert {key[2] for key in pdf_cells(_tables("2-31032017-ap"))} == {"RCH_A"}


@pytest.mark.parametrize(("change", "kept"), [
    (("1.5   0.8\n", "1. 5   0.8\n"), True),           # the text layer splits a number ("1. 5")
    (("Spain -1.0", "Spain - 1.0"), True),
    (("Energy 95.3 -8.7", "Energy 95.3 -8 .7"), True),
    (("1000.0", "1000"), True),                       # the weight without decimal (2-16062017-bp)
    (("Czech Republic 0.3", "Czech Republic\n\n0.3"), True),   # a label alone on its line
    (("> processed food, alcohol & tobacco", "> processed food, alcohol &\ntobacco"), True),
    (("Austria 0.7 1.4", "Austria* 0.7 1.4"), True),  # a footnote mark
    (("Austria 0.7 1.4", "Atlantis 0.7 1.4"), False),  # an area nobody knows
    (("Energy 95.3 -8.7 -0.9", "Energy 95.3 -0.9"), False),     # a row cut short
    # A row the pattern cannot read used to end the table there, dropping it and the rows after.
    (("Hungary -0.2", "Hungary (1) -0.2"), False),
    (("Hungary -0.2 1.1 1.1 1.8 2.4 2.9 2.7", "Hungary -0.2 1.1 1.1 1.8 2.4 2.9 2.7 p"), False),
    (("Services 445.7", "Servicess 445.7"), False),             # an aggregate nobody knows
])
def test_a_pdf_table_reads_whole_or_not_at_all(change: tuple[str, str], kept: bool) -> None:
    """The text layer's variants seen in the real PDFs read as the table does; a row that does
    not fit, or one nobody knows, stops the table instead of ending it early."""
    text = _tables("2-19042017-ap")
    assert change[0] in text
    if kept:
        assert pdf_cells(text.replace(change[0], change[1], 1)) == pdf_cells(text)
    else:
        with pytest.raises(ValueError):
            pdf_cells(text.replace(change[0], change[1], 1))


def test_an_html_table_is_read_whole_or_not_at_all() -> None:
    """The 2026-01 flash's tables (today's page): every cell; a footnote mark on an area
    ("Germany*" in 2-01072026-ap) is read; a row cut short, or an unknown area, raises."""
    tables = html_release((SAMPLE / "pages/2-04022026-ap.html").read_text(encoding="utf-8")).tables
    cells = table_cells(tables)
    assert cells[("EA", "SERV", "RCH_M", "2026-01")] == (-0.4, "er")
    assert cells[("DE", "CP00", "RCH_A", "2025-12")] == (2.0, "")
    marked = [[[f"{row[0]}*" if row[0] == "Germany" else row[0], *row[1:]] for row in table] for table in tables]
    assert table_cells(marked) == cells
    with pytest.raises(ValueError, match="does not fit"):
        table_cells([[*tables[0][:4], tables[0][4][:-1], *tables[0][5:]]])
    with pytest.raises(ValueError, match="unknown area"):
        table_cells([[[("Atlantis" if row[0] == "Germany" else row[0]), *row[1:]] for row in tables[1]]])


def _pdf(lines: list[str]) -> bytes:
    """A one-page PDF whose text layer holds ``lines``."""
    escaped = (line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines)
    stream = ("BT /F1 10 Tf 14 TL 72 720 Td " + " T* ".join(f"({line}) Tj" for line in escaped) + " ET").encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
                b"/Resources << /Font << /F1 5 0 R >> >> >>"),
               b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    body, offsets = b"%PDF-1.4\n", []
    for number, item in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n".encode() + item + b"\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    return body + f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


def test_release_texts_and_notices_are_read_as_the_page_shows_them(run: AdapterRun) -> None:
    """No release text keeps the opening tag of the contact box it was cut at; a notice box of a
    kind other than "Corrigendum" is not dropped quietly but stops the page (a Gap)."""
    assert not [r for r in run.records if r.payload_kind == "release" and "<div" in r.payload["text"]]
    page = (SAMPLE / "pages/2-04022026-ap.html").read_text(encoding="utf-8")
    renamed = page.replace('ecl-notification__title">Corrigendum<', 'ecl-notification__title">Update<')
    assert renamed != page
    with pytest.raises(ValueError, match="notice box 'Update'"):
        html_release(renamed)


def test_an_overwrite_announced_in_other_words_is_not_missed() -> None:
    description = json.loads((SAMPLE / "hicp/prc_hicp_fp-2025-12.json").read_text())["extension"]["description"]
    assert described_updates(description) == {"2025-12": date(2026, 2, 6)}
    with pytest.raises(ValueError, match="in other words"):
        described_updates(description + "<p>The data for March 2026 were revised in April 2026.</p>")
