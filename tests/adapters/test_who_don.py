"""WHO notices: Records, Available-at, the 2020-DON286 pair, PHEIC events and gaps."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.who_don.adapter import WhoDonAdapter
from worldreset.core.models import Record, reason_code
from worldreset.core.time_rules import end_of_day

DON_URL = "https://www.who.int/api/news/diseaseoutbreaknews?$top=100&$skip={skip}"

# Hand-checked 2026-10-29 against the news and speeches listings and the statement pages.
# The window is 2017-01-01..2026-08-31. Each pair is (route, UrlName, display day).
PHEIC_IN_WINDOW = (
    ("newsitems", "ebola-outbreak-in-the-democratic-republic-of-the-congo-declared-a-public-health-emergency-of-international-concern", "2019-07-17"),
    ("newsitems", "final-statement-on-the-8th-meeting-of-the-international-health-regulations", "2020-06-26"),
    ("newsitems", "statement-on-the-second-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-outbreak-of-novel-coronavirus-(2019-ncov)", "2020-01-30"),
    ("newsitems", "statement-on-the-fifteenth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic", "2023-05-05"),
    ("newsitems", "second-meeting-of-the-international-health-regulations-(2005)-(ihr)-emergency-committee-regarding-the-multi-country-outbreak-of-monkeypox", "2022-07-23"),
    ("newsitems", "fifth-meeting-of-the-international-health-regulations-(2005)-(ihr)-emergency-committee-on-the-multi-country-outbreak-of-monkeypox-(mpox)", "2023-05-11"),
    ("newsitems", "who-director-general-declares-mpox-outbreak-a-public-health-emergency-of-international-concern", "2024-08-14"),
    ("speeches", "who-director-general-s-opening-remarks-at-the-media-briefing---5-september-2025", "2025-09-05"),
    ("newsitems", "epidemic-of-ebola-disease-in-the-democratic-republic-of-the-congo-and-uganda-determined-a-public-health-emergency-of-international-concern", "2026-05-17"),
)

NORMAL = {
    "DonId": "2024-DON500", "UrlName": "2024-DON500",
    "Title": "Example outbreak - Country A",
    "OverrideTitle": "Example outbreak – Country A",
    "PublicationDateAndTime": "2024-03-05T23:30:00Z", "PublicationDate": "2024-03-05T00:00:00Z",
    "DateCreated": "2024-03-05T23:45:00Z", "LastModified": "2024-03-06T08:00:00Z",
}
BACKDATED = {
    "DonId": "2026-DON601", "UrlName": "2026-DON601",
    "Title": "Example outbreak - Country B", "OverrideTitle": "",
    "PublicationDateAndTime": "2026-02-10T09:00:00Z", "PublicationDate": "2026-02-10T00:00:00Z",
    "DateCreated": "2026-02-12T10:00:00Z", "LastModified": "2026-02-12T10:00:00Z",
}
MIGRATED = {
    "DonId": "2019-DON900", "UrlName": "2019-DON900",
    "Title": "Example outbreak - Country C", "TitleSuffix": "(note)",
    "PublicationDateAndTime": "2019-06-20T08:00:00Z", "PublicationDate": "2019-06-20T00:00:00Z",
    "DateCreated": "2022-07-28T09:00:00Z", "LastModified": "2022-07-28T09:00:00Z",
}
RECREATED = {
    "DonId": "2022-DON999", "UrlName": "2022-DON999",
    "Title": "Example outbreak - Country D",
    "PublicationDateAndTime": "2022-12-20T09:00:00Z", "PublicationDate": "2022-12-20T00:00:00Z",
    "DateCreated": "2023-01-24T08:00:00Z", "LastModified": "2023-01-24T08:00:00Z",
}
NEAR = {  # re-created, but a capture falls on the display day
    "DonId": "2024-DON700", "UrlName": "2024-DON700",
    "Title": "Example outbreak - Country E",
    "PublicationDateAndTime": "2024-04-19T09:00:00Z", "PublicationDate": "2024-04-19T00:00:00Z",
    "DateCreated": "2024-12-10T09:00:00Z", "LastModified": "2024-12-10T09:00:00Z",
}
DON286_EARLIER = {
    "DonId": "2020-DON286", "UrlName": "influenza-a(h1n2)-variant-virus-brazil",
    "Title": "Influenza A(H1N2) variant virus – Brazil",
    "PublicationDateAndTime": "2020-07-08T22:00:00Z", "DateCreated": "2021-03-01T18:06:57Z",
}
DON286_LATER = {
    "DonId": "2020-DON286", "UrlName": "2020-DON286",
    "Title": "Influenza A(H1N2) variant virus",
    "OverrideTitle": "Influenza A(H1N2) variant virus - Brazil",
    "PublicationDateAndTime": "2020-07-09T18:00:00Z", "DateCreated": "2022-01-05T15:07:12Z",
}
NEWS = {
    "UrlName": "example-committee", "Title": "Example Emergency Committee",
    "PublicationDateAndTime": "2019-07-17T17:00:00Z",
    "ItemDefaultUrl": "/17-07-2019-example-committee",
}
SPEECH = {
    "UrlName": "example-briefing", "Title": "Example briefing",
    "PublicationDateAndTime": "2025-09-05T16:30:00Z",
    "ItemDefaultUrl": "/example-briefing",
}


def _cdx(when: datetime) -> bytes:
    stamp = when.strftime("%Y%m%d%H%M%S")
    return json.dumps([["timestamp", "statuscode"], [stamp, "200"]]).encode()


def _save(raw_root: Path, filename: str, url: str, body: bytes) -> None:
    record_capture(raw_root, filename, url, body, captured_at=datetime(2026, 9, 1, 12, tzinfo=UTC),
                   content_type="application/json")


def write_sample(raw_root: Path) -> dict[str, Any]:
    """A small synthetic capture: one notice per Available-at case, the duplicate pair, and a gap."""
    _save(raw_root, "don/page-0.json", DON_URL.format(skip=0), json.dumps({"value": [
        NORMAL, BACKDATED, MIGRATED, RECREATED, NEAR, DON286_EARLIER, DON286_LATER,
    ]}).encode())
    _save(raw_root, "newsitems/page-0.json", "https://www.who.int/api/news/newsitems",
          json.dumps({"value": [NEWS]}).encode())
    _save(raw_root, "speeches/page-0.json", "https://www.who.int/api/news/speeches",
          json.dumps({"value": [SPEECH]}).encode())
    _save(raw_root, "cdx/2026-DON601.json", "https://web.archive.org/cdx",
          _cdx(datetime(2026, 2, 11, 8, tzinfo=UTC)))
    _save(raw_root, "cdx/2022-DON999.json", "https://web.archive.org/cdx",
          _cdx(datetime(2024, 5, 25, 8, 55, tzinfo=UTC)))
    _save(raw_root, "cdx/2024-DON700.json", "https://web.archive.org/cdx",
          _cdx(datetime(2024, 4, 19, 15, tzinfo=UTC)))
    return {"captures": [
        {"route": "don", "filename": "don/page-0.json"},
        {"route": "don", "filename": "don/page-1.json"},
        {"route": "newsitems", "filename": "newsitems/page-0.json"},
        {"route": "speeches", "filename": "speeches/page-0.json"},
        {"route": "cdx", "filename": "cdx/2026-DON601.json", "url_name": "2026-DON601"},
        {"route": "cdx", "filename": "cdx/2022-DON999.json", "url_name": "2022-DON999"},
        {"route": "cdx", "filename": "cdx/2024-DON700.json", "url_name": "2024-DON700"},
    ]}


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = WhoDonAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = {record.logical_key: record for record in run.records}
    assert set(records) == {
        "2024-DON500", "2026-DON601", "2019-DON900", "2022-DON999", "2024-DON700",
        "influenza-a(h1n2)-variant-virus-brazil", "example-committee", "example-briefing",
    }
    assert "2020-DON286" not in records
    assert run.manifest.counts.duplicate_copies == 1

    assert records["2024-DON500"].available_at == end_of_day(date(2024, 3, 5), "UTC")
    assert records["2024-DON500"].payload["title"] == "Example outbreak – Country A"
    assert records["2019-DON900"].payload["title"] == "Example outbreak - Country C (note)"

    # Lag 1-7 uses the earlier of DateCreated and the first capture, and not before the day ends.
    assert records["2026-DON601"].available_at == datetime(2026, 2, 11, 8, tzinfo=UTC)
    assert records["2019-DON900"].available_at == end_of_day(date(2019, 6, 20), "UTC")
    # No capture near the display day: min(DateCreated, first capture) is DateCreated.
    assert records["2022-DON999"].available_at == datetime(2023, 1, 24, 8, tzinfo=UTC)
    assert records["2022-DON999"].logical_key in run.manifest.extras["recreated_not_on_display_day"]
    # A capture on the display day keeps the end of that day.
    assert records["2024-DON700"].available_at == end_of_day(date(2024, 4, 19), "UTC")
    # The earlier 2020-DON286 row is the one kept. Both display days are before June 2021.
    assert records["influenza-a(h1n2)-variant-virus-brazil"].available_at == end_of_day(date(2020, 7, 8), "UTC")
    assert records["example-committee"].available_at == end_of_day(date(2019, 7, 17), "UTC")
    assert records["example-committee"].payload["item_type"] == "emergency-committee"
    assert records["example-committee"].payload["don_id"] is None
    assert records["example-briefing"].payload["item_type"] == "speech"
    assert records["example-briefing"].payload["who_url"].endswith("/speeches/item/example-briefing")


def test_a_missing_capture_is_a_gap(tmp_path: Path) -> None:
    run = WhoDonAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert reason_code(run.gaps[0].reason) == "missing_file"
    assert any(gap.locator == "don/page-1.json" for gap in run.gaps)


def test_a_pheic_capture_off_the_display_day_opens_at_that_capture(tmp_path: Path) -> None:
    late = dict(NEWS, UrlName="late-pheic", ItemDefaultUrl="/late-pheic")
    _save(tmp_path, "newsitems/page-0.json", "https://www.who.int/api/news/newsitems",
          json.dumps({"value": [late]}).encode())
    first = datetime(2019, 7, 20, 3, tzinfo=UTC)
    _save(tmp_path, "cdx/late-pheic.json", "https://web.archive.org/cdx", _cdx(first))
    run = WhoDonAdapter(tmp_path, {"pheic_url_names": ["late-pheic"], "captures": [
        {"route": "newsitems", "filename": "newsitems/page-0.json"},
        {"route": "cdx", "filename": "cdx/late-pheic.json", "url_name": "late-pheic"},
    ]}).run(run_id="pheic")
    record = run.records[0]
    assert record.available_at == first
    assert record.logical_key in run.manifest.extras["pheic_opened_at_first_capture"]


def test_every_pheic_start_and_end_in_the_window_has_a_record(tmp_path: Path) -> None:
    """Ebola DRC, COVID, mpox 2022 and 2024, and Bundibugyo Ebola on 2026-05-17.

    Polio's PHEIC began on 2014-05-05, before the window, and the forty-fifth meeting
    (published 2026-08-25; the determination is 2026-08-21) still continues it, so the window
    has no polio start or end. Bundibugyo's second meeting on 2026-08-28 also continues that
    PHEIC, so there is no end Record before 2026-08-31. mpox 2024 ended on 2025-09-05, which
    is inside the window; the meeting report dated 2025-10-30 only records that decision.
    """
    by_route: dict[str, list[dict[str, Any]]] = {"newsitems": [], "speeches": []}
    captures: list[dict[str, str]] = []
    for route, name, day in PHEIC_IN_WINDOW:
        by_route[route].append({
            "UrlName": name, "Title": name, "PublicationDateAndTime": f"{day}T12:00:00Z",
            "ItemDefaultUrl": f"/{day[8:10]}-{day[5:7]}-{day[0:4]}-{name}",
        })
        when = datetime.fromisoformat(f"{day}T12:00:00+00:00")
        _save(tmp_path, f"cdx/{name}.json", "https://web.archive.org/cdx", _cdx(when))
        captures.append({"route": "cdx", "filename": f"cdx/{name}.json", "url_name": name})
    for route, items in by_route.items():
        filename = f"{route}/page-0.json"
        _save(tmp_path, filename, f"https://www.who.int/api/news/{route}",
              json.dumps({"value": items}).encode())
        captures.append({"route": route, "filename": filename})
    run = WhoDonAdapter(tmp_path, {
        "pheic_url_names": [name for _, name, _ in PHEIC_IN_WINDOW],
        "captures": captures,
    }).run(run_id="pheic-window")
    assert {record.logical_key for record in run.records} == {name for _, name, _ in PHEIC_IN_WINDOW}
    # A capture on the display day keeps the end of that day.
    for record in run.records:
        assert record.available_at == end_of_day(date.fromisoformat(record.payload["published"]), "UTC")
    assert date(2014, 5, 5) < date(2017, 1, 1)
    assert date(2026, 8, 25) <= date(2026, 8, 31)
    assert date(2026, 8, 28) <= date(2026, 8, 31)


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample, one payload kind, every table column set."""
    return list(WhoDonAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def test_window_dates_are_inside_the_backfill() -> None:
    window_end = date(2026, 8, 31)
    for _, _, day in PHEIC_IN_WINDOW:
        assert date(2017, 1, 1) <= date.fromisoformat(day) <= window_end
