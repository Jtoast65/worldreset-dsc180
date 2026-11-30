"""Drugs @ FDA actions: Records, Available-at and gaps from small synthetic Raw captures.

The synthetic world is seven Wayback copies of the Drugs@FDA zip. Every copy is a whole snapshot, as
FDA's are, so a row that is still true later is repeated in every later copy. Each copy's own time is
the timestamp on the files inside it (Tuesday 14:30 New York, as in FDA's zips until 2025-03).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.drugs_at_fda_actions.acquire import NEW_URL, OLD_URL, acquire
from worldreset.adapters.drugs_at_fda_actions.adapter import DrugsAtFdaActionsAdapter
from worldreset.adapters.wayback import CDX, LISTING_FIELDS, copy_url
from worldreset.core.models import Record

if TYPE_CHECKING:
    from conftest import ArchiveClock

FDA_URL = "https://www.fda.gov/media/89850/download"

# Real column headers; the real files are tab-separated with Windows line endings.
APPLICATIONS = ["ApplNo", "ApplType", "ApplPublicNotes", "SponsorName"]
PRODUCTS = ["ApplNo", "ProductNo", "Form", "Strength", "ReferenceDrug", "DrugName", "ActiveIngredient",
            "ReferenceStandard"]
SUBMISSIONS = ["ApplNo", "SubmissionClassCodeID", "SubmissionType", "SubmissionNo", "SubmissionStatus",
               "SubmissionStatusDate", "SubmissionsPublicNotes", "ReviewPriority"]
CLASSES = ["SubmissionClassCodeID", "SubmissionClassCode", "SubmissionClassCodeDescription"]
# Real lookup rows: 7 is a new molecular entity, 19 is UNKNOWN (no description).
CLASS_ROWS = [["7", "TYPE 1", "Type 1 - New Molecular Entity"], ["19", "UNKNOWN", ""]]
PROPERTIES = ["ApplNo", "SubmissionType", "SubmissionNo", "SubmissionPropertyTypeCode", "SubmissionPropertyTypeID"]
ACTION_JOIN = ["SubmissionType", "j_submissionActionTypeID", "ApplNo", "SubmissionNo", "ActionTypes_LookupID"]
ACTION_TYPES = ["ActionTypes_LookupID", "ActionTypes_LookupDescription", "SupplCategoryLevel1Code",
                "SupplCategoryLevel2Code"]
# Real lookup rows. 46 is the usual one for an original submission: no description at all.
ACTION_TYPE_ROWS = [["8", "Efficacy-New Indication", "EFFICACY", "INDICATION"],
                    ["13", "Labeling", "LABELING", "NOT APPLICABLE"],
                    ["46", "", "", "NOT APPLICABLE"]]
PADDED_ORIG = "ORIG      "      # the join and property tables pad SubmissionType to 10 characters

# application number -> (type, class id, products as (drug name, active ingredient)). Made-up names.
# 900001 has two products (one ingredient, two names). It is also the one orphan application, and
# the one with two action types; the others get the usual "46".
APPS = {
    "205885": ("ANDA", "19", [("GENERICA", "GENERICINE")]),
    "210816": ("ANDA", "19", [("MEDGASA", "OXYGENIC")]),
    "900001": ("NDA", "7", [("NOVELA", "NOVELINE"), ("NOVELA PLUS", "NOVELINE")]),
    "900002": ("NDA", "7", [("BRANDEX", "BRANDINE")]),
    "900003": ("NDA", "7", [("LATEST", "LATESTINE")]),
}
ORPHANS = {"900001"}
ACTIONS = {"900001": ["8", "13"]}


def _table(header: list[str], rows: list[list[str]]) -> bytes:
    return ("\r\n".join("\t".join(row) for row in [header, *rows]) + "\r\n").encode()


def _zip(made_at: tuple[int, int, int, int, int], actions: dict[str, tuple[str, str]],
         sponsors: dict[str, str], *, include_optional: bool = True) -> bytes:
    """One whole-snapshot zip. `actions` is {application: (status, status date)} for each ORIG-1;
    `made_at` is the time stamped on its files, New York time."""
    applications = [[no, APPS[no][0], "", sponsors[no]] for no in actions]
    products = [[no, f"{n:03d}", "TABLET;ORAL", "10MG", "0", name, ingredient, "0"]
                for no in actions for n, (name, ingredient) in enumerate(APPS[no][2], 1)]
    properties = [[no, PADDED_ORIG, "1", "Orphan" if no in ORPHANS else "Null", "5" if no in ORPHANS else "7"]
                  for no in actions] + [[no, PADDED_ORIG, "1", "Null", "31"] for no in actions]
    action_join = [[PADDED_ORIG, str(n), no, "1", kind]
                   for no in actions for n, kind in enumerate(ACTIONS.get(no, ["46"]), 1)]
    submissions = [[no, APPS[no][1], "ORIG", "1", status, f"{day} 00:00:00", "", "STANDARD"]
                   for no, (status, day) in actions.items()]
    files = {"Applications.txt": _table(APPLICATIONS, applications),
             "Products.txt": _table(PRODUCTS, products),
             "Submissions.txt": _table(SUBMISSIONS, submissions),
             "SubmissionClass_Lookup.txt": _table(CLASSES, CLASS_ROWS)}
    if include_optional:
        files.update({"SubmissionPropertyType.txt": _table(PROPERTIES, properties),
                      "Join_Submission_ActionTypes_Lookup.txt": _table(ACTION_JOIN, action_join),
                      "ActionTypes_Lookup.txt": _table(ACTION_TYPES, ACTION_TYPE_ROWS)})
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in files.items():
            archive.writestr(zipfile.ZipInfo(name, date_time=(*made_at, 0)), body)
    return buffer.getvalue()


def _copy(raw_root: Path, stamp: str, made_at: tuple[int, int, int, int, int],
          actions: dict[str, tuple[str, str]], sponsors: dict[str, str] | None = None, *,
          seen_until: str | None = None) -> dict[str, str]:
    """Save one made-up Wayback copy (`stamp` is the Archive's UTC capture time, `seen_until` its last
    capture before the file changed, by default the same); return its selection entry."""
    sponsors = sponsors or {no: "EXAMPLE PHARMA" for no in actions}
    filename = f"wayback/{stamp}/drugsatfda.zip"
    captured_at = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    record_capture(raw_root, filename, copy_url(stamp, FDA_URL), _zip(made_at, actions, sponsors),
                   captured_at=captured_at)
    # wayback.capture_copy saves the copy's headers beside it; wayback.read_copy needs them.
    record_capture(raw_root, f"{filename}.headers.json", copy_url(stamp, FDA_URL),
                   json.dumps({"content-type": "application/zip"}).encode(), captured_at=captured_at)
    return {"filename": filename, "stamp": stamp, "seen_until": seen_until or stamp}


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Seven whole-snapshot copies, one rule each (see the comments), and one named copy never saved."""
    carried = {"210816": ("AP", "2017-08-22")}      # 210816 after its date moved back (copy 3 on)
    copies = [
        # 1. 205885 ORIG-1 is a tentative approval dated Tue 2017-01-10.
        _copy(raw_root, "20170118000000", (2017, 1, 17, 14, 30), {"205885": ("TA", "2017-01-10")}),
        # 2. 210816 ORIG-1 is AP dated Fri 2017-10-20. 205885 is unchanged (no new version).
        _copy(raw_root, "20171101000000", (2017, 10, 31, 14, 30),
              {"205885": ("TA", "2017-01-10"), "210816": ("AP", "2017-10-20")}),
        # 3. 205885's TA is re-dated 2017-11-21; 210816's date moves BACK to 2017-08-22.
        _copy(raw_root, "20180418000000", (2018, 4, 17, 14, 30),
              {"205885": ("TA", "2017-11-21"), **carried}),
        # (a copy named for 2019-01-16 is in the selection below but was never saved: a Gap)
        # 4. 205885 becomes AP dated Fri 2019-03-29. 900001 is AP dated Fri 2019-03-08, the Friday
        #    before daylight time began.
        _copy(raw_root, "20190410000000", (2019, 4, 9, 14, 30),
              {"205885": ("AP", "2019-03-29"), **carried, "900001": ("AP", "2019-03-08")}),
        # 5. 900002 is AP dated Tue 2019-05-28; this is the first copy made after that action.
        _copy(raw_root, "20190605000000", (2019, 6, 4, 14, 30),
              {"205885": ("AP", "2019-03-29"), **carried, "900001": ("AP", "2019-03-08"),
               "900002": ("AP", "2019-05-28")},
              {"205885": "EXAMPLE PHARMA", "210816": "EXAMPLE PHARMA", "900001": "EXAMPLE PHARMA",
               "900002": "OLD SPONSOR"}),
        # 6. The sponsor of 900002 changes (a company bought another): not a new version of the action.
        _copy(raw_root, "20200603000000", (2020, 6, 2, 14, 30),
              {"205885": ("AP", "2019-03-29"), **carried, "900001": ("AP", "2019-03-08"),
               "900002": ("AP", "2019-05-28")},
              {"205885": "EXAMPLE PHARMA", "210816": "EXAMPLE PHARMA", "900001": "EXAMPLE PHARMA",
               "900002": "NEW SPONSOR"}),
        # 7. "Today's" copy, the only one that has 900003 (AP dated Tue 2026-10-20).
        _copy(raw_root, "20261023000000", (2026, 10, 22, 14, 30),
              {"205885": ("AP", "2019-03-29"), **carried, "900001": ("AP", "2019-03-08"),
               "900002": ("AP", "2019-05-28"), "900003": ("AP", "2026-10-20")},
              {"205885": "EXAMPLE PHARMA", "210816": "EXAMPLE PHARMA", "900001": "EXAMPLE PHARMA",
               "900002": "NEW SPONSOR", "900003": "TODAY SPONSOR"}),
    ]
    copies.insert(3, {"filename": "wayback/20190116000000/drugsatfda.zip", "stamp": "20190116000000",
                      "seen_until": "20190116000000"})
    return {"copies": copies}


def _utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def _run(tmp_path: Path) -> Any:
    return DrugsAtFdaActionsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")


def _versions(run: Any, key: str) -> list[Record]:
    return sorted((r for r in run.records if r.logical_key == key), key=lambda r: r.available_at)


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    """Each version opens at the end of the 5th business day after its status date, New York time."""
    run = _run(tmp_path)
    opens = {(r.logical_key, r.payload["status"], r.payload["status_date"]): r.available_at
             for r in run.records}
    # Tue 2017-01-10: Mon 2017-01-16 is MLK Day, so the 5th business day is Wed 2017-01-18 (winter time).
    assert opens["205885:ORIG:1", "TA", "2017-01-10"] == _utc(2017, 1, 19, 4, 59, 59, 999999)
    # Tue 2017-11-21: Thursday 2017-11-23 is Thanksgiving, so the 5th business day is Wed 2017-11-29.
    # No copy shows the row for months, but none made after that day lacks it either.
    assert opens["205885:ORIG:1", "TA", "2017-11-21"] == _utc(2017, 11, 30, 4, 59, 59, 999999)
    # The plan review's example: Fri 2019-03-29, 5th business day Fri 2019-04-05, end of day New York
    # (daylight time).
    assert opens["205885:ORIG:1", "AP", "2019-03-29"] == _utc(2019, 4, 6, 3, 59, 59, 999999)
    # Fri 2017-10-20: 5th business day Fri 2017-10-27.
    assert opens["210816:ORIG:1", "AP", "2017-10-20"] == _utc(2017, 10, 28, 3, 59, 59, 999999)
    # Fri 2019-03-08, before daylight time began on 2019-03-10, but its 5th business day (Fri 2019-03-15)
    # is after, so the end of that day is 03:59 UTC, not 04:59.
    assert opens["900001:ORIG:1", "AP", "2019-03-08"] == _utc(2019, 3, 16, 3, 59, 59, 999999)
    assert opens["900002:ORIG:1", "AP", "2019-05-28"] == _utc(2019, 6, 5, 3, 59, 59, 999999)
    assert len(run.records) == 8 and len(opens) == 8


def test_a_change_between_copies_is_a_new_version(tmp_path: Path) -> None:
    run = _run(tmp_path)
    first, redated, full = _versions(run, "205885:ORIG:1")
    assert [(r.payload["status"], r.payload["status_date"]) for r in (first, redated, full)] == [
        ("TA", "2017-01-10"), ("TA", "2017-11-21"), ("AP", "2019-03-29")]
    # The first print stays; the later copies repeating the AP add no version.
    assert first.available_at < redated.available_at < full.available_at
    assert len(_versions(run, "210816:ORIG:1")) == 2


def test_a_date_moved_backwards_opens_at_the_first_copy_that_has_it(tmp_path: Path) -> None:
    """210816's 2017-08-22 date is 'old', but the 2017-10-31 copy, made long after its 5th business day,
    still showed 2017-10-20. So it opens at the first copy that has it: 2018-04-17 14:30 New York."""
    run = _run(tmp_path)
    original, moved = _versions(run, "210816:ORIG:1")
    assert (original.payload["status_date"], original.available_at) == (
        "2017-10-20", _utc(2017, 10, 28, 3, 59, 59, 999999))
    assert (moved.payload["status_date"], moved.available_at) == ("2017-08-22", _utc(2018, 4, 17, 18, 30))


@pytest.mark.parametrize(("next_built", "opens"), [
    # FDA served its 2025-01-14 build until at least 2025-02-07 (the Archive's last capture of it), so
    # the row opens when the next copy, built 2025-02-25, became public: at its build time.
    ((2025, 2, 25, 14, 30), _utc(2025, 2, 25, 19, 30)),
    # A copy built before the older one's last capture was not posted yet: its first capture counts.
    ((2025, 2, 4, 14, 30), _utc(2025, 2, 27, 3, 37, 59)),
])
def test_a_copy_still_served_after_the_rule_time_holds_the_row_back(
        tmp_path: Path, next_built: tuple[int, int, int, int, int], opens: datetime) -> None:
    """The last capture of a copy, not its build time, shows the row was still missing. By the rule
    alone, Mon 2025-01-13 opens at the end of Tue 2025-01-21 (Mon 2025-01-20 is MLK Day and
    Inauguration Day), two weeks before the Archive saw FDA still serving the file without it."""
    frozen = _copy(tmp_path, "20250126204337", (2025, 1, 14, 14, 30), {"900001": ("AP", "2019-03-08")},
                   seen_until="20250207034428")
    later = _copy(tmp_path, "20250227033759", next_built,
                  {"900001": ("AP", "2019-03-08"), "900002": ("AP", "2025-01-13")})
    run = DrugsAtFdaActionsAdapter(tmp_path, {"copies": [frozen, later]}).run(run_id="frozen")
    (action,) = _versions(run, "900002:ORIG:1")
    assert action.available_at == opens and action.availability.precision == "exact"


def test_application_fields_come_from_the_first_copy_after_the_action(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (action,) = _versions(run, "900002:ORIG:1")          # the sponsor change adds no version
    assert action.payload["sponsor"] == "OLD SPONSOR"    # not the later NEW SPONSOR (the Ubrelvy case)
    assert (action.payload["drug_name"], action.payload["active_ingredient"]) == ("BRANDEX", "BRANDINE")


def test_todays_copy_is_used_only_when_no_older_copy_has_the_application(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (action,) = _versions(run, "900003:ORIG:1")
    assert action.payload["sponsor"] == "TODAY SPONSOR"
    assert action.available_at == _utc(2026, 10, 28, 3, 59, 59, 999999)


def test_the_record_keeps_only_what_was_true_on_the_action_day(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (action,) = _versions(run, "900001:ORIG:1")
    assert action.payload == {
        "appl_no": "900001", "appl_type": "NDA", "sponsor": "EXAMPLE PHARMA",
        "drug_name": "NOVELA; NOVELA PLUS", "active_ingredient": "NOVELINE",
        "submission_type": "ORIG", "submission_no": 1,
        "submission_class": "Type 1 - New Molecular Entity", "review_priority": "STANDARD",
        "orphan": True, "action_types": ["Efficacy-New Indication", "Labeling"],
        "status": "AP", "status_date": "2019-03-08",
    }   # no form, strength, marketing status, TE code, reference flag or document list


def test_the_orphan_flag_is_true_only_with_an_orphan_property_row(tmp_path: Path) -> None:
    """SubmissionPropertyType has a row per property; most say Null. Its SubmissionType is padded."""
    run = _run(tmp_path)
    flags = {r.payload["appl_no"]: r.payload["orphan"] for r in run.records}
    assert flags == {"205885": False, "210816": False, "900001": True, "900002": False, "900003": False}


def test_several_products_give_each_distinct_name_and_ingredient_once(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (action,) = _versions(run, "900001:ORIG:1")      # two products: two names, one ingredient
    assert action.payload["drug_name"] == "NOVELA; NOVELA PLUS"
    assert action.payload["active_ingredient"] == "NOVELINE"


def test_several_action_types_are_a_list_and_a_blank_label_is_left_out(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (many,) = _versions(run, "900001:ORIG:1")        # two action types, in join order
    assert many.payload["action_types"] == ["Efficacy-New Indication", "Labeling"]
    (blank,) = _versions(run, "900002:ORIG:1")       # action type 46 has no description
    assert blank.payload["action_types"] == []


def test_evidence_matches_where_the_time_came_from(tmp_path: Path) -> None:
    """A time computed from the status date is day evidence; a copy's time (the safety check) is exact."""
    run = _run(tmp_path)
    by_key = {(r.logical_key, r.payload["status_date"]): r.availability for r in run.records}
    computed = by_key["205885:ORIG:1", "2019-03-29"]
    assert (computed.precision, computed.source_local_zone) == ("day", "America/New_York")
    late = by_key["210816:ORIG:1", "2017-08-22"]
    assert late.precision == "exact"


def test_a_copy_that_was_never_saved_is_a_gap(tmp_path: Path) -> None:
    run = _run(tmp_path)
    assert [gap.locator for gap in run.gaps] == ["wayback/20190116000000/drugsatfda.zip"]


def _digest(body: bytes) -> str:
    return base64.b32encode(hashlib.sha1(body).digest()).decode()


def _archive(monkeypatch: pytest.MonkeyPatch, bodies: dict[str, bytes], listings: dict[str, list[list[str]]],
             today: bytes) -> list[str]:
    """Answer the Archive's listings and copies, and FDA's own file, from made-up bytes (no network)."""
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        asked.append(url)
        if url.startswith(CDX):
            rows = listings.get(request.url.params["url"])
            return httpx.Response(200, text=json.dumps([LISTING_FIELDS, *rows]) if rows else "")
        if url in bodies:
            return httpx.Response(200, content=iter([bodies[url]]))
        if url == NEW_URL:
            return httpx.Response(200, content=iter([today]))
        raise AssertionError(f"unexpected request {url}")

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **options: client(transport=httpx.MockTransport(answer), **options))
    return asked


def _world(*, first_has_optional: bool = True) -> tuple[bytes, bytes, bytes]:
    both = {"205885": ("TA", "2017-01-10"), "210816": ("AP", "2017-10-20")}
    later = {"205885": ("AP", "2019-03-29"), "210816": ("AP", "2017-08-22")}
    sponsors = {"205885": "EXAMPLE PHARMA", "210816": "EXAMPLE PHARMA"}
    return (_zip((2017, 10, 31, 14, 30), both, sponsors, include_optional=first_has_optional),
            _zip((2019, 4, 9, 14, 30), later, sponsors),
            _zip((2026, 10, 22, 14, 30), later, sponsors))


def test_acquire_takes_one_copy_per_change_and_todays_file_and_the_adapter_reads_them(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archive_clock: ArchiveClock) -> None:
    """The zip was at the old URL until 2019-04 and is at the new one after. A revisit (status "-")
    of unchanged bytes adds no copy; today's file is FDA's own download, dated by the time inside it."""
    first, second, today = _world(first_has_optional=False)
    old_copy, new_copy = "20171031150246", "20190410120000"
    asked = _archive(
        monkeypatch,
        {copy_url(old_copy, OLD_URL): first, copy_url(new_copy, NEW_URL): second},
        {OLD_URL: [[old_copy, OLD_URL, _digest(first), "200", "100"]],
         NEW_URL: [[new_copy, NEW_URL, _digest(second), "200", "100"],
                   ["20190417120000", NEW_URL, _digest(second), "-", "100"]]}, today)
    chosen = acquire(tmp_path, {"start_day": "2017-01-01", "end_day": "2026-08-31", "today": NEW_URL})
    assert [c["filename"] for c in chosen["copies"]] == [
        f"wayback/{old_copy}/drugsatfda.zip", f"wayback/{new_copy}/drugsatfda.zip", "today/drugsatfda.zip"]
    assert [c["stamp"] for c in chosen["copies"][:2]] == [old_copy, new_copy] and chosen["unserved"] == []
    # The revisit is not fetched, but it shows FDA still served the same bytes then.
    assert [c["seen_until"] for c in chosen["copies"]] == [old_copy, "20190417120000", chosen["copies"][2]["stamp"]]
    assert copy_url("20190417120000", NEW_URL) not in asked          # the revisit is never fetched
    run = DrugsAtFdaActionsAdapter(tmp_path, chosen).run(run_id="acquired")
    assert not run.gaps
    ta, ap = _versions(run, "205885:ORIG:1")
    assert (ta.available_at, ap.available_at) == (_utc(2017, 1, 19, 4, 59, 59, 999999),
                                                 _utc(2019, 4, 6, 3, 59, 59, 999999))
    assert len(run.records) == 4        # today's file repeats the AP rows, so it adds no version


def test_a_cut_keeps_only_the_chosen_applications(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                  archive_clock: ArchiveClock) -> None:
    first, _, today = _world()
    _archive(monkeypatch, {copy_url("20171031150246", OLD_URL): first},
             {OLD_URL: [["20171031150246", OLD_URL, _digest(first), "200", "100"]]}, today)
    chosen = acquire(tmp_path, {"start_day": "2017-10-31", "end_day": "2017-10-31", "today": NEW_URL,
                                "cut": ["205885"]})
    assert chosen["copies"][0]["filename"] == "cut/20171031150246/drugsatfda.zip"
    with zipfile.ZipFile(tmp_path / chosen["copies"][0]["filename"]) as archive:
        assert archive.read("Submissions.txt").decode().count("\n") == 2              # header + 205885
        assert b"210816" not in archive.read("Join_Submission_ActionTypes_Lookup.txt")
        assert b"Type 1 - New Molecular Entity" in archive.read("SubmissionClass_Lookup.txt")   # lookups stay whole
        assert {info.date_time for info in archive.infolist()} == {(2017, 10, 31, 14, 30, 0)}
    run = DrugsAtFdaActionsAdapter(tmp_path, chosen).run(run_id="cut")
    assert {r.logical_key for r in run.records} == {"205885:ORIG:1"} and not run.gaps


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample, which should hold one of each payload kind:
    tests/adapters/test_registry.py checks that they read as SPEC.shape declares and that each
    filter field holds the type its catalog entry declares."""
    return list(DrugsAtFdaActionsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
