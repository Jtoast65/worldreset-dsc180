"""Drugs@FDA actions: one Record per submission version, read from Wayback copies of FDA's zip.

A selection names the saved copies of the zip (acquire.py writes it). ``stamp`` is the first capture
of a copy's content, ``seen_until`` the last capture before the file changed (UTC; for today's file
both are the download time):

    {"copies": [{"filename": "wayback/20190410000000/drugsatfda.zip", "stamp": "20190410000000",
                 "seen_until": "20190417120000"}, ...]}

Each copy is a whole snapshot of the tables. A submission is keyed ApplNo x SubmissionType x
SubmissionNo; its version is its status and status date. Only what was true on the action day is
kept: the submission's own columns, plus the application's sponsor, drug name and ingredient from
the first copy made after the action (today's copy only when no older one has the application).

When a version becomes visible:
- the end of the 5th business day after its status date, New York time;
- unless an earlier copy, one that lacks it, was still served after that time: then when the first
  copy that has it became public.
A copy is public from the timestamp on the files inside its zip, unless the Archive still served an
older copy after that time (the file was built but not yet posted): then from its own first capture.
The last capture of a copy, not its build time, is what shows a row was still missing: FDA's file
stayed at its 2025-01-14 build until at least 2025-02-07, and 449 rows dated from 2025-01-13 were
missing from it after their 5th business day. A later version never opens before the earlier one of
the same submission, and a submission gone from a later copy gets a tombstone.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Snapshot, changes, tombstone
from worldreset.adapters.wayback import read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "drugs-at-fda-actions"
ARCHETYPE = "event_tables"
ADAPTER_VERSION = "drugs-at-fda-actions-v1"      # raise it whenever a parsing or time rule changes
ZONE = "America/New_York"
LICENSE_TAG = "us-fda:us-government-public-domain:no-obligations"
BUSINESS_DAYS = 5          # the old copies show about 98% of rows in by day 5 (about 75% by day 2)
# A copy without a CORE table is unreadable (a Gap). The tables behind the orphan flag and the action
# types may be missing from older zips: those two fields are then unknown (null), never guessed.
CORE = ("Applications", "Products", "Submissions", "SubmissionClass_Lookup")
OPTIONAL = ("SubmissionPropertyType", "Join_Submission_ActionTypes_Lookup", "ActionTypes_Lookup")


# ---------- business days ----------

def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta((weekday - first.weekday()) % 7 + 7 * (n - 1))


def _observed(day: date) -> date:
    """A fixed-date holiday on a Saturday is observed on the Friday, on a Sunday on the Monday."""
    return day - timedelta(1) if day.weekday() == 5 else day + timedelta(1) if day.weekday() == 6 else day


@cache
def _holidays(year: int) -> frozenset[date]:
    last_monday_may = date(year, 5, 31) - timedelta(date(year, 5, 31).weekday())
    days = {_nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3), last_monday_may,
            _nth_weekday(year, 9, 0, 1), _nth_weekday(year, 10, 0, 2), _nth_weekday(year, 11, 3, 4)}
    fixed = [(1, 1), (7, 4), (11, 11), (12, 25)] + ([(6, 19)] if year >= 2021 else [])
    days |= {_observed(date(year, month, day)) for month, day in fixed}
    # Inauguration Day is a holiday for federal employees around Washington, FDA's included
    # (5 U.S.C. 6103(c)): January 20 after each presidential election, the 21st when the 20th is a Sunday.
    if year % 4 == 1:
        days.add(date(year, 1, 21) if date(year, 1, 20).weekday() == 6 else date(year, 1, 20))
    # Days federal offices were closed by executive order: the national days of mourning for
    # G. H. W. Bush and J. Carter, and Christmas Eves (EO 13854, 13900, 13961, 14129) and
    # 2025-12-26 (EO 14371).
    days |= {day for day in CLOSED_BY_ORDER if day.year == year}
    return frozenset(days)


CLOSED_BY_ORDER = (date(2018, 12, 5), date(2018, 12, 24), date(2019, 12, 24), date(2020, 12, 24),
                   date(2024, 12, 24), date(2025, 1, 9), date(2025, 12, 24), date(2025, 12, 26))


def is_business_day(day: date) -> bool:
    # January 1 of next year can be observed on December 31.
    return day.weekday() < 5 and day not in _holidays(day.year) and day not in _holidays(day.year + 1)


def business_day_after(day: date, count: int) -> date:
    """The ``count``-th business day after ``day`` (weekends and federal holidays skipped)."""
    while count:
        day += timedelta(1)
        count -= is_business_day(day)
    return day


# ---------- reading one copy of the zip ----------

@dataclass(frozen=True)
class Copy:
    """One readable copy: its time and the tables the Record keeps."""

    filename: str
    capture: CapturedArtifact
    made_at: datetime                                       # the timestamp on the zip's files, UTC
    first_seen: datetime                                    # the first capture of this content
    seen_until: datetime                                    # the last capture before the file changed
    stamp: str                                              # made_at as YYYYMMDDHHMMSS
    actions: dict[str, tuple[str, date, dict[str, Any]]]    # key -> status, status date, submission fields
    applications: dict[str, dict[str, Any]]                 # ApplNo -> sponsor, drug name, ingredient


def _text(body: bytes) -> str:
    """FDA's files are not all UTF-8 (the public notes of Submissions.txt)."""
    try:
        return body.decode("utf-8-sig")
    except UnicodeDecodeError:
        return body.decode("cp1252", errors="replace")


def _rows(archive: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    stream = io.StringIO(_text(archive.read(f"{name}.txt")), newline="")
    return [{k.strip(): (v or "").strip() for k, v in row.items() if k is not None}
            for row in csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)]


def _distinct(values: list[str]) -> str:
    return "; ".join(dict.fromkeys(value for value in values if value))


def _read(recorder: RunRecorder, item: Mapping[str, str]) -> Copy:
    filename = item["filename"]
    capture = recorder.load(filename)
    archive = zipfile.ZipFile(io.BytesIO(read_copy(recorder.load, filename)))
    present = set(archive.namelist())
    missing = [name for name in CORE if f"{name}.txt" not in present]
    if missing:
        raise ValueError(f"missing tables {missing}")
    has_orphans = "SubmissionPropertyType.txt" in present
    has_actions = {"Join_Submission_ActionTypes_Lookup.txt", "ActionTypes_Lookup.txt"} <= present
    stamped = max(datetime(*info.date_time, tzinfo=ZoneInfo(ZONE)) for info in archive.infolist())
    made_at = stamped.astimezone(UTC)

    classes = {row["SubmissionClassCodeID"]: row["SubmissionClassCodeDescription"] or row["SubmissionClassCode"]
               for row in _rows(archive, "SubmissionClass_Lookup")}
    action_labels = ({row["ActionTypes_LookupID"]: row["ActionTypes_LookupDescription"]
                      for row in _rows(archive, "ActionTypes_Lookup")} if has_actions else {})
    orphans = {(row["ApplNo"], row["SubmissionType"], row["SubmissionNo"])
               for row in (_rows(archive, "SubmissionPropertyType") if has_orphans else [])
               if row["SubmissionPropertyTypeCode"].lower() == "orphan"}
    joined: dict[tuple[str, str, str], list[tuple[int, str]]] = {}
    for row in (_rows(archive, "Join_Submission_ActionTypes_Lookup") if has_actions else []):
        label = action_labels.get(row["ActionTypes_LookupID"], "")
        if label.strip(" -"):
            joined.setdefault((row["ApplNo"], row["SubmissionType"], row["SubmissionNo"]), []).append(
                (int(row["j_submissionActionTypeID"]), label))

    products: dict[str, list[dict[str, str]]] = {}
    for row in _rows(archive, "Products"):
        products.setdefault(row["ApplNo"], []).append(row)
    applications = {}
    for row in _rows(archive, "Applications"):
        found = products.get(row["ApplNo"], [])
        applications[row["ApplNo"]] = {
            "appl_type": row["ApplType"], "sponsor": row["SponsorName"],
            "drug_name": _distinct([p["DrugName"] for p in found]),
            "active_ingredient": _distinct([p["ActiveIngredient"] for p in found])}

    actions = {}
    for row in _rows(archive, "Submissions"):
        appl, kind, number = row["ApplNo"], row["SubmissionType"], row["SubmissionNo"]
        try:
            status_day = date.fromisoformat(row["SubmissionStatusDate"][:10])
            fields = {"appl_no": appl, "submission_type": kind, "submission_no": int(number),
                      "submission_class": classes.get(row["SubmissionClassCodeID"]),
                      "review_priority": row["ReviewPriority"] or None,
                      "orphan": ((appl, kind, number) in orphans) if has_orphans else None,
                      "action_types": ([label for _, label in sorted(joined.get((appl, kind, number), []))]
                                       if has_actions else None)}
        except ValueError:
            recorder.raw_only_row(f"{filename}#{appl}:{kind}:{number}", "invalid_status_date_or_number")
            continue
        actions[f"{appl}:{kind}:{number}"] = (row["SubmissionStatus"], status_day, fields)
    seen = [datetime.strptime(item[name], "%Y%m%d%H%M%S").replace(tzinfo=UTC) for name in ("stamp", "seen_until")]
    return Copy(filename, capture, made_at, *seen, made_at.strftime("%Y%m%d%H%M%S"), actions, applications)


# ---------- the Adapter ----------

class DrugsAtFdaActionsAdapter:
    """One Record per submission version across the selected copies, with explicit Gaps."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        copies: list[Copy] = []
        for item in sorted(self.selection.get("copies", []), key=lambda c: c["stamp"]):
            try:
                copies.append(_read(recorder, item))
            except (OSError, ValueError, KeyError, zipfile.BadZipFile, csv.Error) as error:
                recorder.gap(item["filename"], f"capture_unavailable:{type(error).__name__}")
        copies.sort(key=lambda c: c.made_at)
        for locator in self.selection.get("unserved", []):
            recorder.gap(locator, "copy_not_served")
        usable: list[Copy] = []
        for copy in copies:         # snapshots must come strictly one after another
            if usable and copy.made_at <= usable[-1].made_at:
                if copy.made_at != usable[-1].made_at or copy.capture.sha256 != usable[-1].capture.sha256:
                    recorder.gap(copy.filename, "copy_time_not_after_previous_copy")
                # else: the same zip captured twice (the Archive's copy and today's file): one snapshot
            else:
                usable.append(copy)
        by_stamp = {copy.stamp: copy for copy in usable}
        # A copy is public from the time inside its zip, unless the Archive still served an older copy
        # after that time: then the file was built but not yet posted, and its own first capture is
        # the earliest evidence.
        public: dict[str, tuple[datetime, str]] = {}
        served_until: datetime | None = None
        for copy in usable:
            public[copy.stamp] = ((copy.made_at, "zip_time") if served_until is None or copy.made_at > served_until
                                  else (copy.first_seen, "first_capture"))
            served_until = max(served_until or copy.seen_until, copy.seen_until)

        snapshots = [Snapshot(
            vintage_key=copy.stamp, order=copy.stamp, available_at=public[copy.stamp][0],
            availability=AvailabilityEvidence("exact", "exact_payload_capture",
                                              f"{copy.capture.locator}#{public[copy.stamp][1]}", ZONE),
            provenance=copy.capture.as_provenance(),
            rows={key: {"status": status, "status_date": day.isoformat()}
                  for key, (status, day, _) in copy.actions.items()}) for copy in usable]

        opened: dict[str, datetime] = {}        # when each submission's latest Record opened
        for change in changes(snapshots):
            snapshot, key = change.snapshot, change.key
            copy = by_stamp[snapshot.vintage_key]
            if change.deleted:
                recorder.record(tombstone(SOURCE_ID, ARCHETYPE, key, snapshot, LICENSE_TAG))
                opened[key] = max(opened.get(key, snapshot.available_at), snapshot.available_at)
                continue
            status, status_day, fields = copy.actions[key]
            by_rule = end_of_day(business_day_after(status_day, BUSINESS_DAYS), ZONE)
            # Every copy before this one lacks this version; one still served after the rule's time
            # shows the row was not public then (its last capture counts, not its build time).
            late = any(other.made_at < copy.made_at and other.seen_until > by_rule for other in usable)
            opens, evidence = (snapshot.available_at, AvailabilityEvidence(
                "exact", "exact_payload_capture", f"{copy.capture.locator}#key={key}")) if late else (
                by_rule, AvailabilityEvidence(
                    "day", "source_declared_time",
                    f"{copy.capture.locator}#key={key};status_date={status_day.isoformat()}", ZONE))
            opens = max(opens, opened.get(key, opens))          # never before the earlier version
            opened[key] = opens

            appl = fields["appl_no"]
            action_over = end_of_day(status_day, ZONE)
            source = next((other for other in usable
                           if other.made_at > action_over and appl in other.applications), copy)
            application = source.applications.get(appl, {})
            # An application with no row in Applications.txt (1,449 in 2026) has empty text here.
            payload = {**fields, **{name: application.get(name, "") for name in
                                    ("appl_type", "sponsor", "drug_name", "active_ingredient")},
                       "status": status, "status_date": status_day.isoformat()}
            recorder.record(Record(
                record_id=f"{SOURCE_ID}:{key}:{snapshot.vintage_key}", source_id=SOURCE_ID,
                archetype=ARCHETYPE, logical_key=key, vintage_key=snapshot.vintage_key,
                native_order=snapshot.order, available_at=opens, availability=evidence,
                payload_kind="action", payload=payload,
                provenance={**copy.capture.as_provenance(),
                            "application_fields_from": source.capture.locator},
                license_tag=LICENSE_TAG))
        return recorder.finish()