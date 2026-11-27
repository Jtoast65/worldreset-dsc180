"""ECB monetary policy decisions: Records, Available-at and Gaps from the real sample.

The sample (``samples/ecb-decisions``) holds four press-release pages as the ECB served them on
2026-11-11 and the selection ``acquire.py`` wrote for them: the PEPP release, the last 13:45
decision (2022-06-09), the first 14:15 one (2022-07-21) and 2024-09-12.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import load_capture, record_capture
from worldreset.adapters.ecb_decisions import acquire as acquire_module
from worldreset.adapters.ecb_decisions import title
from worldreset.adapters.ecb_decisions.adapter import (
    EcbDecisionsAdapter,
    decision_day,
    decision_time,
    key_rates,
    page_text,
)
from worldreset.core.models import AdapterRun, Record

SAMPLE = Path(__file__).parents[2] / "samples" / "ecb-decisions"
CAPTURED = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample's pages and selection, copied under ``raw_root``."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((SAMPLE / "selection.json").read_text())


def _run(raw_root: Path, selection: dict[str, Any]) -> AdapterRun:
    return EcbDecisionsAdapter(raw_root, selection).run(run_id="test")


def _by_key(run: AdapterRun) -> dict[str, Record]:
    return {record.logical_key: record for record in run.records}


def test_each_release_opens_at_its_rule_time(tmp_path: Path) -> None:
    run = _run(tmp_path, write_sample(tmp_path))
    opens = {key: record.available_at for key, record in _by_key(run).items()}
    assert opens == {
        # 13:45 Frankfurt (CEST) up to 2022-06-09, 14:15 from 2022-07-21; the rates row with it.
        "mp220609": datetime(2022, 6, 9, 11, 45, tzinfo=UTC),
        "mp220609:key_rates": datetime(2022, 6, 9, 11, 45, tzinfo=UTC),
        "mp220721": datetime(2022, 7, 21, 12, 15, tzinfo=UTC),
        "mp220721:key_rates": datetime(2022, 7, 21, 12, 15, tzinfo=UTC),
        "mp240912": datetime(2024, 9, 12, 12, 15, tzinfo=UTC),
        "mp240912:key_rates": datetime(2024, 9, 12, 12, 15, tzinfo=UTC),
        # PEPP is a document only, at its own pub_timestamp: 23:45 CET, after the teleconference.
        "pr200318_1": datetime(2020, 3, 18, 22, 45, tzinfo=UTC),
    }
    assert run.gaps == ()


@pytest.mark.parametrize(("day", "opens"), [
    # Each equals the ECB's own pub_timestamp for that release (foedb, read 2026-11-13).
    (date(2017, 10, 26), datetime(2017, 10, 26, 11, 45, tzinfo=UTC)),   # 13:45 CEST, last Thursday of summer time
    (date(2020, 10, 29), datetime(2020, 10, 29, 12, 45, tzinfo=UTC)),   # 13:45 CET
    (date(2022, 6, 9), datetime(2022, 6, 9, 11, 45, tzinfo=UTC)),       # the last 13:45
    (date(2022, 7, 21), datetime(2022, 7, 21, 12, 15, tzinfo=UTC)),     # the first 14:15
    (date(2025, 10, 30), datetime(2025, 10, 30, 13, 15, tzinfo=UTC)),   # 14:15 CET
    (date(2026, 3, 19), datetime(2026, 3, 19, 13, 15, tzinfo=UTC)),     # 14:15 CET, before summer time
])
def test_the_decision_time_follows_frankfurt_time(day: date, opens: datetime) -> None:
    assert decision_time(day) == opens


def test_every_record_names_its_decision_day(tmp_path: Path) -> None:
    """Regression: a selection naming ``days`` (the sample's) wrote ``decision_day: null``, so the
    filter found nothing and no press release joined its rates row."""
    records = _by_key(_run(tmp_path, write_sample(tmp_path)))
    days = {key: record.payload["decision_day"] for key, record in records.items()}
    assert days == {"mp220609": "2022-06-09", "mp220609:key_rates": "2022-06-09",
                    "mp220721": "2022-07-21", "mp220721:key_rates": "2022-07-21",
                    "mp240912": "2024-09-12", "mp240912:key_rates": "2024-09-12",
                    "pr200318_1": "2020-03-18"}
    assert title(records["mp240912"]) == "ECB press release 2024-09-12: Monetary policy decisions"


def test_the_text_stops_before_the_site_topic_tags(tmp_path: Path) -> None:
    """Regression: the text ran on into "Related topics ... Disclaimer", site navigation that the
    ECB added to older pages after publication; it now ends with the release's last sentence."""
    records = _by_key(_run(tmp_path, write_sample(tmp_path)))
    assert records["mp220609"].payload["text"].endswith(
        "these decisions at a press conference starting at 14:30 CET today.")
    assert records["pr200318_1"].payload["text"].endswith(
        "transmission of its monetary policy in all jurisdictions of the euro area.")


# The end of pr200430 (TLTRO III, 2020-04-30) in the ECB's markup; the press officer's name, mail
# address and number are replaced, the rest is as printed.
TLTRO_END = (
    "<main><p>The change of the start date of the lending performance assessment period to 1 March "
    "2020 will be set forth in a third amendment that will be published shortly on the ECB’s "
    "website and subsequently in the Official Journal of the European Union.</p>\n <p><strong>For "
    "media queries, please contact </strong><a href=\"mailto:press-officer\"><strong>Firstname "
    "Lastname</strong></a><strong>, tel.: +49 69 1344 0000.</strong></p>\n <h4>Notes</h4>\n <ul>\n "
    "<li>The ECB announced TLTRO III on 7 March 2019<em> </em>and details on 6 June 2019.</li></ul>"
    "</main>")


def test_the_media_contact_sentence_is_cut_and_the_notes_kept() -> None:
    """Regression: pr200430, pr200430_1 and pr220615 named a press officer and their phone number
    in the text; Records must hold no personal data."""
    assert page_text(TLTRO_END).endswith(
        "in the Official Journal of the European Union. Notes The ECB announced TLTRO III on 7 March "
        "2019 and details on 6 June 2019.")


@pytest.mark.parametrize("contact", [
    "Firstname Lastname, Tel.: 069 1344 0000.",
    "Firstname Lastname, tel: 069 1344 0000.",
    "Firstname Lastname, firstname.lastname@example.org.",
    "For media enquiries please contact Firstname Lastname.",
    "Media contact: Firstname Lastname, +49 69 1344 0000.",
])
def test_a_contact_in_another_form_gaps_the_document_and_keeps_the_rates(
        tmp_path: Path, contact: str) -> None:
    """Regression: only a lower-case "tel." or a "+49 6..." number was caught, and that dropped the
    release with its rates row under page_unavailable. Any contact cue left after the cut, in any
    case, now withholds the text alone; the rates do not depend on the contact."""
    selection = {**write_sample(tmp_path), "days": ["2024-09-12"]}
    edited = _edit_page(tmp_path, "pages/ecb.mp240912~67cb23badb.en.html",
                        b"3.65% and 3.90% respectively.",
                        b"3.65% and 3.90% respectively. " + contact.encode())
    run = _run(edited, selection)
    assert sorted(_by_key(run)) == ["mp240912:key_rates"]
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("pages/ecb.mp240912~67cb23badb.en.html", "personal_data_in_text")]


def test_a_document_only_release_the_listing_restamps_stops_the_run(tmp_path: Path) -> None:
    """Regression: PEPP opened at whatever pub_timestamp the listing gave. The database stamps
    the 2017 decisions at local midnight; the same stamp on PEPP opened it 23 h 45 min early."""
    selection = write_sample(tmp_path)
    pepp = next(release for release in selection["releases"] if "pr200318_1" in release["path"])
    pepp["pub_timestamp"] = int(datetime(2020, 3, 17, 23, 0, tzinfo=UTC).timestamp())
    with pytest.raises(ValueError, match="pr200318_1"):
        _run(tmp_path, selection)


@pytest.mark.parametrize(("path", "day"), [
    ("/press/pr/date/1999/html/pr991215.en.html", date(1999, 12, 15)),     # was read as 2099
    ("/press/pr/date/2017/html/pr170119.en.html", date(2017, 1, 19)),
    ("/press/pr/date/2024/html/ecb.mp240912~67cb23badb.en.html", date(2024, 9, 12)),
])
def test_the_decision_day_takes_its_year_from_the_page_folder(path: str, day: date) -> None:
    assert decision_day(path) == day


def test_key_rates_rows_as_printed(tmp_path: Path) -> None:
    records = _by_key(_run(tmp_path, write_sample(tmp_path)))
    rows = {key: {k: records[key].payload[k] for k in ("mro", "mlf", "dfr", "change_bp", "effective_date")}
            for key in ("mp220609:key_rates", "mp220721:key_rates", "mp240912:key_rates")}
    assert rows == {
        # Guidance for the July meeting ("intends to raise ... by 25") is not this decision.
        "mp220609:key_rates": {"mro": "0.00", "mlf": "0.25", "dfr": "-0.50", "change_bp": 0,
                               "effective_date": None},
        "mp220721:key_rates": {"mro": "0.50", "mlf": "0.75", "dfr": "0.00", "change_bp": 50,
                               "effective_date": "2022-07-27"},
        # The printed DFR cut; MRO and MLF fell 60 bp with the narrowed spread.
        "mp240912:key_rates": {"mro": "3.65", "mlf": "3.90", "dfr": "3.50", "change_bp": -25,
                               "effective_date": "2024-09-18"},
    }


@pytest.mark.parametrize(("text", "expected"), [
    # 2019-09-12: the DFR in one sentence, MRO and MLF in a "respectively" sentence; no effective date.
    (("At today’s meeting the Governing Council of the ECB took the following monetary policy "
      "decisions: (1) The interest rate on the deposit facility will be decreased by 10 basis points "
      "to -0.50%. The interest rate on the main refinancing operations and the rate on the marginal "
      "lending facility will remain unchanged at their current levels of 0.00% and 0.25% respectively."),
     {"dfr": "-0.50", "mro": "0.00", "mlf": "0.25", "change_bp": -10, "effective_date": None}),
    # 2020-12-10: "per cent" instead of "%".
    (("First, the interest rate on the main refinancing operations and the interest rates on the "
      "marginal lending facility and the deposit facility will remain unchanged at 0.00 per cent, "
      "0.25 per cent and -0.50 per cent respectively."),
     {"mro": "0.00", "mlf": "0.25", "dfr": "-0.50", "change_bp": 0, "effective_date": None}),
    # 2022-06-09: guidance on the next meeting before the decision to leave the rates unchanged.
    (("Accordingly, and in line with the Governing Council’s policy sequencing, the Governing Council "
      "intends to raise the key ECB interest rates by 25 basis points at its July monetary policy "
      "meeting. In the meantime, the Governing Council decided to leave the interest rate on the main "
      "refinancing operations and the interest rates on the marginal lending facility and the deposit "
      "facility unchanged at 0.00%, 0.25% and -0.50% respectively."),
     {"mro": "0.00", "mlf": "0.25", "dfr": "-0.50", "change_bp": 0, "effective_date": None}),
    # 2024-09-12: a cut, spread sentences in basis points, the rates in two sentences.
    (("The Governing Council decided to lower the deposit facility rate by 25 basis points. In "
      "addition, as announced on 13 March 2024 following the operational framework review, the "
      "spread between the interest rate on the main refinancing operations and the deposit facility "
      "rate will be set at 15 basis points. The spread between the rate on the marginal lending "
      "facility and the rate on the main refinancing operations will remain unchanged at 25 basis "
      "points. Accordingly, the deposit facility rate will be decreased to 3.50%. The interest rates "
      "on the main refinancing operations and the marginal lending facility will be decreased to "
      "3.65% and 3.90% respectively. The changes will take effect from 18 September 2024."),
     {"dfr": "3.50", "mro": "3.65", "mlf": "3.90", "change_bp": -25, "effective_date": "2024-09-18"}),
], ids=["2019-09-12", "2020-12-10", "2022-06-09", "2024-09-12"])
def test_rate_sentences_as_the_ecb_printed_them(text: str, expected: dict[str, Any]) -> None:
    assert key_rates(text) == expected


@pytest.mark.parametrize("sentence", [
    "Counterparties should please contact their national central bank.",
    "The Governing Council held its meeting by telephone.",
])
def test_an_ordinary_sentence_with_a_contact_word_keeps_the_text(tmp_path: Path, sentence: str) -> None:
    """Regression: a "please contact" or "telephone." alone withheld the text; a cue now needs a
    number, an address or the media-queries lead-in."""
    selection = {**write_sample(tmp_path), "days": ["2024-09-12"]}
    edited = _edit_page(tmp_path, "pages/ecb.mp240912~67cb23badb.en.html",
                        b"3.65% and 3.90% respectively.",
                        b"3.65% and 3.90% respectively. " + sentence.encode())
    run = _run(edited, selection)
    assert sentence in _by_key(run)["mp240912"].payload["text"] and run.gaps == ()


def _edit_page(raw_root: Path, name: str, old: bytes, new: bytes) -> Path:
    """A copy of the sample's pages under ``raw_root/edited`` with one page's bytes edited."""
    page = load_capture(raw_root, name)
    body = page.path.read_bytes()
    assert body.count(old) == 1
    edited = raw_root / "edited"
    shutil.copytree(raw_root / "pages", edited / "pages")
    for path in (edited / name, edited / (name + ".capture.json")):
        path.unlink()
    record_capture(edited, name, page.url, body.replace(old, new), captured_at=CAPTURED)
    return edited


def test_an_unrecognised_rate_sentence_keeps_the_document_and_fails_closed(tmp_path: Path) -> None:
    selection = write_sample(tmp_path)
    run = _run(_edit_page(tmp_path, "pages/ecb.mp240912~67cb23badb.en.html",
                          b"3.65% and 3.90% respectively", b"3.65% respectively"), selection)
    records = _by_key(run)
    assert "mp240912" in records and "mp240912:key_rates" not in records
    assert [gap.reason.split(":")[0] for gap in run.gaps] == ["key_rates_not_recognised"]


def test_a_missing_page_is_a_gap(tmp_path: Path) -> None:
    selection = {**write_sample(tmp_path), "days": ["2022-07-21"]}
    (tmp_path / "pages/ecb.mp220721~53e5bdd317.en.html").unlink()
    run = _run(tmp_path, selection)
    assert run.records == ()
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("pages/ecb.mp220721~53e5bdd317.en.html", "page_unavailable:FileNotFoundError")]


def test_a_type_92_release_with_another_title_is_a_raw_only_row(tmp_path: Path) -> None:
    """No such release is listed today: the ECB filed PEPP, TLTRO and PELTRO (2020) as type 92
    with their own titles, and DOCUMENT_ONLY names them. A future one is counted, not served."""
    selection = write_sample(tmp_path)
    selection["releases"].append({
        "id": 22023, "pub_timestamp": 1586274300, "type": 92,
        "title": "ECB announces package of temporary collateral easing measures",
        "path": "/press/pr/date/2020/html/ecb.pr200407~2472a8ccda.en.html",
        "filename": "pages/ecb.pr200407~2472a8ccda.en.html"})
    run = _run(tmp_path, {**selection, "days": [*selection["days"], "2020-04-07"]})
    assert len(run.records) == 7 and run.raw_only_rows == 1
    assert [gap.reason for gap in run.gaps] == ["not_a_decision_release"]


@pytest.mark.parametrize(("start", "end", "keys", "frontier"), [
    # The window ends at midnight Frankfurt (CEST: 21:59:59.999999 UTC).
    ("2022-06-09", "2022-06-09", ["mp220609", "mp220609:key_rates"],
     datetime(2022, 6, 9, 21, 59, 59, 999999, tzinfo=UTC)),
    ("2022-06-10", "2022-07-20", [], None),      # no capture read, so no frontier stated
])
def test_a_window_of_days_bounds_the_records_and_states_its_frontier(
        tmp_path: Path, start: str, end: str, keys: list[str], frontier: datetime | None) -> None:
    selection = {key: value for key, value in write_sample(tmp_path).items() if key != "days"}
    run = _run(tmp_path, {**selection, "start_day": start, "end_day": end})
    assert sorted(_by_key(run)) == keys
    assert run.manifest.complete_coverage_frontier == frontier


# --- acquire.py --------------------------------------------------------------------------------

HEADER = ["id", "pub_timestamp", "year", "issue_number", "type", "JEL_Code", "Taxonomy",
          "boardmember", "Authors", "documentTypes", "publicationProperties",
          "childrenPublication", "relatedPublications"]
# Two releases as the ECB's listing gave them on 2026-11-13 (Taxonomy and links shortened): the
# 2024-09-12 decision (type 92) and the 2020-04-07 collateral release (type 1, never listed).
LISTED = [
    {"id": 41140, "pub_timestamp": 1726143300, "year": 2024, "issue_number": 0, "type": 92,
     "JEL_Code": None, "Taxonomy": "Key ECB interest rates|Monetary policy", "boardmember": None,
     "Authors": None, "documentTypes": ["/press/pr/date/2024/html/ecb.mp240912~67cb23badb.en.html"],
     "publicationProperties": {"Title": "Monetary policy decisions"}, "childrenPublication": [],
     "relatedPublications": []},
    {"id": 22023, "pub_timestamp": 1586274300, "year": 2020, "issue_number": 0, "type": 1,
     "JEL_Code": None, "Taxonomy": "Collateral|Monetary policy", "boardmember": None,
     "Authors": None, "documentTypes": ["/press/pr/date/2020/html/ecb.pr200407~2472a8ccda.en.html"],
     "publicationProperties": {"Title": "ECB announces package of temporary collateral easing measures"},
     "childrenPublication": [], "relatedPublications": []},
]


def _database(version: str, header: list[str]) -> dict[str, bytes]:
    """The bodies the ECB serves for one build of its publications database, by URL."""
    base = f"{acquire_module.DATABASE}/{version}/h{version}"
    chunk = [row[field] for row in LISTED for field in header]
    return {acquire_module.DATABASE + "/versions.json":
                json.dumps([{"version": version, "hash": f"h{version}"}]).encode(),
            base + "/metadata.json":
                json.dumps({"header": header, "total_records": 2, "chunk_size": 250}).encode(),
            base + "/data/0/chunk_0.json": json.dumps(chunk).encode()}


def test_each_run_reads_the_listing_afresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: a rerun into the same Raw folder reused the saved versions.json and so read a
    database path the ECB had since removed. The fake stands in for the network only; like
    ``capture_url`` it reuses a file already saved. The second build also reorders the header,
    which the fields are read by."""
    page = (SAMPLE / "pages/ecb.mp240912~67cb23badb.en.html").read_bytes()
    served: dict[str, bytes] = {}

    def fetch(raw_root: Path, filename: str, url: str) -> Any:
        if (Path(raw_root) / filename).exists():
            return load_capture(raw_root, filename)
        return record_capture(raw_root, filename, url, served[url], captured_at=CAPTURED)

    monkeypatch.setattr(acquire_module, "capture_url", fetch)
    selection = {"start_day": "2024-09-01", "end_day": "2024-09-30"}
    pages = {acquire_module.BASE_URL + LISTED[0]["documentTypes"][0]: page}
    reordered = [*HEADER[:9], "publicationProperties", "documentTypes", *HEADER[11:]]
    results = []
    for version, header in (("1", HEADER), ("2", reordered)):
        served = {**_database(version, header), **pages}        # the old build is gone
        results.append(acquire_module.acquire(tmp_path, selection))
    assert [result["listing"]["version"] for result in results] == ["1", "2"]
    assert results[1]["releases"] == [{
        "id": 41140, "pub_timestamp": 1726143300, "type": 92, "title": "Monetary policy decisions",
        "path": LISTED[0]["documentTypes"][0], "filename": "pages/ecb.mp240912~67cb23badb.en.html"}]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: press releases and key-rate rows."""
    return list(_run(tmp_path, write_sample(tmp_path)).records)
