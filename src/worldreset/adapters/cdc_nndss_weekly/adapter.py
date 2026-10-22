"""Offline reconstruction of frozen NNDSS weekly rows with release-specific evidence."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from pathlib import Path

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

from .evidence import LICENSE, ZONE, covers, mmwr_day, stacks_day, stacks_info, stacks_listing
from .io import load_http
from .parser import METRICS, ParseError, crosswalk, parse_row, week_end
from .selection import (
    PAGE_SIZE,
    data_url,
    listing_url,
    metadata_url,
    mmwr_url,
    selected_weeks,
    tables,
    validate,
    wanted_periods,
)

SOURCE_ID = "cdc-nndss-weekly"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "cdc-nndss-weekly-v1"


def interval(year, week):
    day = week_end(year, week)
    return (day - timedelta(days=6)).isoformat(), day.isoformat()


class CdcNndssWeeklyAdapter:
    def __init__(self, raw_root, selection):
        self.raw_root, self.selection = Path(raw_root), dict(selection)
        self.start, self.end = validate(selection)

    def run(self, *, run_id):
        recorder = RunRecorder(
            SOURCE_ID,
            ADAPTER_VERSION,
            run_id=run_id,
            raw_root=self.raw_root,
            selection=self.selection,
            discovery_cursor=self.end.isoformat(),
        )
        gap_keys = set()

        def gap(locator, reason, span):
            key = locator, reason, span
            if key not in gap_keys:
                recorder.gap(locator, reason, time_range=span)
                gap_keys.add(key)

        def read(url, suffix="json", projection=None):
            return load_http(recorder, url, suffix, projection)

        def failure(error, fallback):
            return str(error) if isinstance(error, ParseError) else fallback

        releases = {url: None for url in self.selection.get("releases", [])}
        proofs, observed = {}, set()
        selected = wanted_periods(self.selection)
        for year, week in selected:
            span = interval(year, week)
            if year == 2017:
                url = mmwr_url(week)
                try:
                    artifact = read(url, "html")
                    day, basis = mmwr_day(artifact.path.read_bytes(), year, week)
                    if day > artifact.captured_at.date():
                        raise ParseError("publication_after_capture")
                    proofs.setdefault((year, week), []).append(
                        {
                            "day": day,
                            "basis": basis,
                            "title": "MMWR weekly tables",
                            "text": "",
                            "provenance": [artifact.as_provenance()],
                        }
                    )
                except (OSError, ValueError, KeyError, TypeError) as error:
                    gap(url, failure(error, "invalid_or_missing_mmwr"), span)
            elif "releases" not in self.selection:
                url, seen = listing_url(year, week), set()
                try:
                    while url:
                        if url in seen:
                            raise ParseError("stacks_pagination_loop")
                        seen.add(url)
                        artifact = read(url, "html")
                        items, url = stacks_listing(artifact.path.read_bytes(), url)
                        releases.update(
                            {
                                u: (year, week)
                                for u, e in items.items()
                                if (e["year"], e["week"]) == (year, week)
                            }
                        )
                except (OSError, ValueError, KeyError, TypeError) as error:
                    gap(
                        listing_url(year, week),
                        failure(error, "invalid_or_missing_stacks_listing"),
                        span,
                    )
        for url, expected in sorted(releases.items()):
            span = (
                interval(*expected) if expected else (self.start.isoformat(), self.end.isoformat())
            )
            try:
                page = read(url, "html")
                _, year, week, _, pdf_url = stacks_info(page.path.read_bytes(), url)
                span = interval(year, week)
                if expected and expected != (year, week):
                    raise ParseError("release_week_mismatch")
                if (year, week) not in selected:
                    raise ParseError("release_outside_selection")
                pdf = read(pdf_url, "pdf")
                day, basis, title, text = stacks_day(
                    page.path.read_bytes(), pdf.path.read_bytes(), url, year, week
                )
                if day > min(page.captured_at.date(), pdf.captured_at.date()):
                    raise ParseError("publication_after_capture")
                proofs.setdefault((year, week), []).append(
                    {
                        "day": day,
                        "basis": basis,
                        "title": title,
                        "text": text,
                        "provenance": [page.as_provenance(), pdf.as_provenance()],
                    }
                )
            except (OSError, ValueError, KeyError, TypeError) as error:
                gap(url, failure(error, "invalid_or_missing_release"), span)
        copies = recorder.native_copies()
        counts = {"parsed_rows": 0, "outside_publication_window": 0}
        try:
            for table in tables(self.selection, read):
                year = table["year"]
                weeks = selected_weeks(self.selection, table)
                if not weeks:
                    continue
                span = (interval(year, min(weeks))[0], interval(year, max(weeks))[1])
                url = metadata_url(table["id"])
                try:
                    meta_capture = read(url, projection="schema")
                    meta = json.loads(meta_capture.path.read_bytes())["data"]
                    if meta["id"] != table["id"] or not meta["name"].startswith("NNDSS"):
                        raise ParseError("dataset_metadata_mismatch")
                    mapping = crosswalk(meta, year)
                    for offset in range(0, 100000000, PAGE_SIZE):
                        url = data_url(table, mapping, weeks, offset)
                        capture = read(url)
                        data = json.loads(capture.path.read_bytes())
                        if not isinstance(data, list):
                            raise ParseError("invalid_data_page")
                        for index, row in enumerate(data):
                            locator = capture.locator + f"#row={index + 1}"
                            try:
                                for payload, reason in parse_row(row, mapping, table["id"]):
                                    if reason:
                                        recorder.raw_only_row(locator, reason, time_range=span)
                                        continue
                                    week = payload["mmwr_week"]
                                    row_span = interval(payload["year"], week)
                                    if payload["year"] != year or week not in weeks:
                                        raise ParseError("row_outside_selection")
                                    if (
                                        table.get("areas")
                                        and payload["native_area"] not in table["areas"]
                                    ):
                                        raise ParseError("row_outside_selection")
                                    if (
                                        table.get("diseases")
                                        and payload["native_disease"] not in table["diseases"]
                                    ):
                                        raise ParseError("row_outside_selection")
                                    counts["parsed_rows"] += 1
                                    observed.add((year, week))
                                    # CDC's published errata identifies these historical rewrites.
                                    # Without an original-print witness, do not attach corrected API values
                                    # to the original release date, even if another dataset copy agrees.
                                    if (
                                        year == 2019
                                        and week == 52
                                        and payload["disease"].startswith("measles")
                                        or year == 2020
                                        and week == 29
                                        and payload["area"] == "CALIFORNIA"
                                    ):
                                        gap(locator, "known_revised_week_unrecovered", row_span)
                                        continue
                                    matches = [
                                        p
                                        for p in proofs.get((year, week), [])
                                        if year == 2017
                                        or covers(
                                            payload["disease"],
                                            p["title"],
                                            p["text"],
                                            mapping["layout"] == "national",
                                        )
                                    ]
                                    if not matches:
                                        gap(
                                            f"{table['id']}:{year}-W{week:02d}:{payload['disease']}",
                                            "publication_evidence_unrecovered",
                                            row_span,
                                        )
                                        continue
                                    if payload["disease"].startswith("measles") and any(
                                        re.search(
                                            r"Measles data.*?updated on",
                                            p["text"][:1200],
                                            re.IGNORECASE | re.DOTALL,
                                        )
                                        for p in matches
                                    ):
                                        gap(locator, "known_revised_week_unrecovered", row_span)
                                        continue
                                    proof = max(matches, key=lambda p: p["day"])
                                    day = proof["day"]
                                    if not self.start <= day <= self.end:
                                        counts["outside_publication_window"] += 1
                                        continue
                                    payload.update(
                                        publication_day=day.isoformat(),
                                        publication_rule=proof["basis"],
                                    )
                                    native = json.dumps(
                                        [
                                            payload[k]
                                            for k in ("disease", "area", "year", "mmwr_week")
                                        ]
                                    )
                                    key = hashlib.sha256(native.encode()).hexdigest()[:24]
                                    identity = f"{year}-W{week:02d}:{key}:{day.isoformat()}"
                                    record = Record(
                                        record_id=f"{SOURCE_ID}:{identity}",
                                        source_id=SOURCE_ID,
                                        archetype=ARCHETYPE,
                                        logical_key=native,
                                        vintage_key=day.isoformat(),
                                        native_order=day.isoformat(),
                                        available_at=end_of_day(day, ZONE),
                                        availability=AvailabilityEvidence(
                                            "day",
                                            "source_declared_time",
                                            f"{proof['provenance'][0]['url']}; {proof['basis']}; {day}",
                                            ZONE,
                                        ),
                                        payload_kind="nndss_weekly",
                                        payload=payload,
                                        provenance={
                                            **capture.as_provenance(),
                                            "row": index + 1,
                                            "dataset_id": table["id"],
                                            "schema_capture": meta_capture.as_provenance(),
                                            "release_evidence": proof["provenance"],
                                            "attribution": "Source: CDC. Available free on CDC.gov. No CDC or US Government endorsement.",
                                        },
                                        license_tag=LICENSE,
                                    )
                                    # Compare normalized meaning, not spelling, schema or transport provenance.
                                    content = {
                                        k: payload[k]
                                        for k in (
                                            "disease",
                                            "area",
                                            "year",
                                            "mmwr_week",
                                            *METRICS,
                                            "flags",
                                            "provisional",
                                        )
                                    }
                                    # A '-' beside a numeric value in the long schema is a
                                    # placeholder, not a conflicting missing-value observation.
                                    # Original flags stay verbatim in the retained payload and Raw.
                                    content["flags"] = {
                                        k: v if payload[k] is None else ""
                                        for k, v in payload["flags"].items()
                                    }
                                    copies.add(
                                        identity,
                                        content=content,
                                        item=record,
                                        time_range=(day.isoformat(), day.isoformat()),
                                    )
                            except (ValueError, TypeError, KeyError) as error:
                                recorder.raw_only_row(
                                    locator, failure(error, "invalid_row"), time_range=span
                                )
                        if len(data) < PAGE_SIZE:
                            break
                except (OSError, ValueError, KeyError, TypeError) as error:
                    gap(url, failure(error, "invalid_or_missing_data"), span)
        except (OSError, ValueError, KeyError, TypeError) as error:
            gap(
                None,
                failure(error, "invalid_or_missing_catalog"),
                (self.start.isoformat(), self.end.isoformat()),
            )
        for record in copies.kept():
            recorder.record(record)
        for year, week in selected:
            if (year, week) not in observed:
                gap(None, "historical_week_data_unrecovered", interval(year, week))
        if "tables" in self.selection:
            gap(None, "selection_subsampled", (self.start.isoformat(), self.end.isoformat()))
        # Archive discovery and provisional APIs cannot certify complete historical coverage.
        return recorder.finish(extras=counts)
