"""Eurostat euro-indicator releases, and the HICP rows each flash and final prints (see README.md).

A selection names the feed pages, the release window and the captures read:

    {"feed_pages": ["feed/page-1.xml"], "start_day": "2025-12-01", "end_day": "2026-03-31",
     "codes": ["2-19012026-ap"],                     # optional: only these releases' documents
     "hicp": [{"filename": "hicp/prc_hicp_fp-2025-12.json", "month": "2025-12"}],
     "pdfs": [{"code": "2-08122020-ap", "filename": "pdf/2-08122020-AP-EN.pdf",
               "wayback": "pdf/2-08122020-AP-EN.wayback.pdf"}]}     # wayback optional

Documents: one ``release`` Record per feed entry published inside the window: title, summary
and, where a PDF capture is listed, its text. The ``t=`` of a PDF URL is its upload time: a
PDF uploaded after publication opens at ``t=``, and the first version is the Wayback copy from
before ``t=`` when one is listed, else the feed's title and summary.

HICP rows: one ``hicp`` Record per coicop x geo x month and release (FLS flash, FIN final) for
the ten aggregates the flash prints, at the release's ``<published>`` time. Each row is checked
against the figure the release prints (the euro area headline in the title); a mismatch keeps
the printed value as the first print, and the dataset value is a later version only at a dated
correction (``CORRECTIONS``), else a Gap.
"""

from __future__ import annotations

import io
import json
import re
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

from worldreset.adapters._eurostat.feed import gdp_estimate, headline_rate, hicp_release, parse_feed
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "eurostat-releases"
ARCHETYPE = "text_documents"
ADAPTER_VERSION = "eurostat-releases-v1"
ZONE = "Europe/Luxembourg"
LICENSE_TAG = "eurostat:cc-by-4.0:cite-eurostat"
UNITS = {"RCH_A": "annual_rate", "RCH_M": "monthly_rate", "I15": "index"}
# The ten aggregates the flash estimate prints, with readable labels. prc_hicp_fpd (ECOICOP 2,
# from 2026-01) calls the all-items index TOTAL; it is stored as CP00 like before.
AGGREGATES = {
    "CP00": "All-items HICP",
    "TOT_X_NRG": "All-items excluding energy",
    "TOT_X_NRG_FOOD_NP": "All-items excluding energy and unprocessed food",
    "TOT_X_NRG_FOOD": "All-items excluding energy, food, alcohol and tobacco (core inflation)",
    "FOOD": "Food, alcohol and tobacco",
    "FOOD_P": "Processed food, alcohol and tobacco",
    "FOOD_NP": "Unprocessed food",
    "NRG": "Energy",
    "IGD_NNRG": "Non-energy industrial goods",
    "SERV": "Services",
}
PUBLISHED_CODE = {"TOTAL": "CP00"}
HEADLINE_GEO = "EA"
# Dated corrections of first-release cells: (month, release) -> when the dataset value opened,
# its evidence, and the cells it changed (geo, coicop, unit). A cell listed with ``printed`` None
# had a first print that no capture here holds: its first-print row leaves it null.
CORRECTIONS: dict[tuple[str, str], dict[str, Any]] = {
    ("2025-12", "FIN"): {
        "at": end_of_day(date(2026, 2, 6), ZONE),
        "reference": "prc_hicp_fp dataset description: updated 2026-02-06 (end of day Luxembourg)",
        "cells": [("EA", "CP00", "RCH_A")]},
    ("2026-01", "FLS"): {
        "at": at_local(date(2026, 2, 5), time(11, 0), ZONE),
        "reference": "2-04022026-ap corrigendum: updated 2026-02-05 11:00 Luxembourg, flagged r in table 1",
        "cells": [("EA", "FOOD", "RCH_M"), ("EA", "FOOD_NP", "RCH_A"), ("EA", "FOOD_NP", "RCH_M"),
                  ("EA", "IGD_NNRG", "RCH_M"), ("EA", "SERV", "RCH_M")]},
    ("2026-01", "FIN"): {
        "at": end_of_day(date(2026, 3, 3), ZONE),
        "reference": "prc_hicp_fpd dataset description: January 2026 published 2026-02-25 was "
                     "updated on 3 March 2026 (end of day Luxembourg)",
        "cells": [("EA", "TOT_X_NRG_FOOD_NP", "RCH_A")]},
}
_T = re.compile(r"[?&]t=(\d{13})")
# Theme prefixes of the general news releases Eurostat filed in the euro-indicators collection
# in 2017-2020 (none of them after 2020): they are not euro-indicator releases.
GENERAL_NEWS_THEMES = frozenset({"1", "5", "7", "8", "9"})


def is_general_news(code: str, published: datetime) -> bool:
    return published.year <= 2020 and code.split("-", 1)[0] in GENERAL_NEWS_THEMES


def _day(text: str) -> date:
    return date.fromisoformat(text)


class EurostatReleasesAdapter:
    """Read the feed pages, then the release documents and the HICP rows the selection names."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start, self.end = _day(selection["start_day"]), _day(selection["end_day"])
        if self.end < self.start:
            raise ValueError("end_day is before start_day")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        entries: dict[str, dict[str, Any]] = {}
        feed_capture = None
        for page in self.selection.get("feed_pages", []):
            try:
                capture = recorder.load(page)
                for entry in parse_feed(capture.path.read_bytes()):
                    entry["capture"] = capture
                    entries.setdefault(entry["code"], entry)
                feed_capture = feed_capture or capture
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(page, f"feed_unavailable:{type(error).__name__}")
        hicp_by_month: dict[tuple[str, str], dict[str, Any]] = {}
        for entry in entries.values():
            day = entry["published"].date()
            kind = hicp_release(entry["title"], day)
            entry["release"] = kind[0] if kind else gdp_estimate(entry["title"], day)
            if kind:
                hicp_by_month.setdefault((kind[1], kind[0]), entry)
        self._documents(recorder, entries)
        for item in self.selection.get("hicp", []):
            self._hicp(recorder, item, hicp_by_month)
        return recorder.finish(extras={"feed_entries": len(entries)})

    # Documents -----------------------------------------------------------------------------

    def _documents(self, recorder: RunRecorder, entries: dict[str, dict[str, Any]]) -> None:
        codes = self.selection.get("codes")
        pdfs = {item["code"]: item for item in self.selection.get("pdfs", [])}
        for code, entry in sorted(entries.items(), key=lambda pair: pair[1]["published"]):
            if not self.start <= entry["published"].date() <= self.end:
                continue
            if codes is not None and code not in codes:
                continue
            if is_general_news(code, entry["published"]):
                continue
            published = entry["published"]
            base = f"{entry['title']}\n\n{entry['summary']}"
            pdf = pdfs.get(code)
            if pdf is None:
                recorder.record(self._release(entry, base, published, "feed",
                                              f"{entry['link']}#published", entry["capture"]))
                continue
            try:
                capture = recorder.load(pdf["filename"])
                text = _pdf_text(capture.path.read_bytes())
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(pdf.get("filename"), f"pdf_unavailable:{type(error).__name__}",
                             period=published.date().isoformat())
                recorder.record(self._release(entry, base, published, "feed",
                                              f"{entry['link']}#published", entry["capture"]))
                continue
            found = _T.search(capture.url)
            uploaded = datetime.fromtimestamp(int(found.group(1)) / 1000, UTC) if found else None
            if uploaded is None or uploaded <= published:
                recorder.record(self._release(entry, f"{base}\n\n{text}", published, "pdf",
                                              f"{capture.url}#published", capture))
                continue
            # Re-uploaded after publication: today's PDF opens at its upload time.
            first, first_capture, first_kind = base, entry["capture"], "feed"
            if pdf.get("wayback"):
                try:
                    copy = recorder.load(pdf["wayback"])
                    first = f"{base}\n\n{_pdf_text(copy.path.read_bytes())}"
                    first_capture, first_kind = copy, "wayback-pdf"
                except (OSError, ValueError) as error:
                    recorder.gap(pdf["wayback"], f"wayback_pdf_unavailable:{type(error).__name__}",
                                 period=published.date().isoformat())
            recorder.record(self._release(entry, first, published, first_kind,
                                          f"{first_capture.url}#published", first_capture))
            recorder.record(self._release(entry, f"{base}\n\n{text}", uploaded, "pdf-reupload",
                                          f"{capture.url}#t={found.group(1)}", capture))

    def _release(self, entry: dict[str, Any], text: str, at: datetime, version: str,
                 reference: str, capture: Any) -> Record:
        code = entry["code"]
        basis = "direct_public_time" if version.startswith("pdf-reupload") else "source_declared_time"
        return Record(
            record_id=f"{SOURCE_ID}:{code}:{version}", source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=f"release:{code}", vintage_key=version, native_order=None,
            available_at=at,
            availability=AvailabilityEvidence("exact", basis, reference),
            payload_kind="release",
            payload={"release_code": code, "release": entry.get("release"),
                     "release_day": entry["published"].date().isoformat(),
                     "title": entry["title"], "text": text, "url": entry["link"],
                     "version": version},
            provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        )

    # HICP rows ------------------------------------------------------------------------------

    def _hicp(self, recorder: RunRecorder, item: dict[str, Any],
              releases: dict[tuple[str, str], dict[str, Any]]) -> None:
        month = item["month"]
        try:
            capture = recorder.load(item["filename"])
            cube = _Cube(json.loads(capture.path.read_bytes()))
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(item.get("filename"), f"hicp_unavailable:{type(error).__name__}", period=month)
            return
        for release in ("FLS", "FIN"):
            entry = releases.get((month, release))
            if entry is None:
                recorder.gap(capture.locator, f"release_not_in_feed:{release}", period=month)
                continue
            correction = CORRECTIONS.get((month, release))
            corrected = set(correction["cells"]) if correction else set()
            printed = headline_rate(entry["title"])
            for geo, geo_label in cube.labels("geo").items():
                for code in cube.coicops():
                    coicop = PUBLISHED_CODE.get(code, code)
                    if coicop not in AGGREGATES:
                        continue
                    values = {name: cube.value(release=release, geo=geo, coicop=code, unit=unit, time=month)
                              for unit, name in UNITS.items()}
                    if all(value is None for value, _ in values.values()):
                        continue
                    first = {name: value for name, (value, _) in values.items()}
                    flags = {name: status for name, (_, status) in values.items() if status}
                    cells = {unit for g, c, unit in corrected if (g, c) == (geo, coicop)}
                    notes: list[str] = []
                    later = False
                    if geo == HEADLINE_GEO and coicop == "CP00" and printed is not None \
                            and first["annual_rate"] is not None \
                            and abs(float(printed) - first["annual_rate"]) > 1e-9:
                        first["annual_rate"] = float(printed)
                        notes.append("annual_rate_as_printed_in_title")
                        if "RCH_A" in cells:
                            later = True
                        else:
                            recorder.gap(capture.locator, "dataset_value_undated:"
                                         f"{release}:{geo}:{coicop}:annual_rate={values['annual_rate'][0]}",
                                         period=month)
                    for unit in sorted(cells - ({"RCH_A"} if notes else set())):
                        first[UNITS[unit]] = None
                        notes.append(f"first_print_not_captured:{UNITS[unit]}")
                        recorder.gap(capture.locator, f"first_print_not_captured:{release}:{geo}:{coicop}:{unit}",
                                     period=month)
                        later = True
                    common = {"entry": entry, "month": month, "release": release, "geo": geo,
                              "geo_label": geo_label, "coicop": coicop, "published_code": code,
                              "flags": flags, "capture": capture, "dataset": cube.dataset}
                    recorder.record(_hicp_record(**common, values=first, notes=notes,
                                                 at=entry["published"], version=release,
                                                 reference=f"{entry['link']}#published"))
                    if later:
                        dataset_values = {name: value for name, (value, _) in values.items()}
                        recorder.record(_hicp_record(
                            **common, values=dataset_values, notes=["dataset_correction"],
                            at=correction["at"], version=f"{release}-corrected-{correction['at'].date()}",
                            reference=correction["reference"]))


def _hicp_record(*, entry: dict[str, Any], month: str, release: str, geo: str, geo_label: str,
                 coicop: str, published_code: str, flags: dict[str, str], capture: Any,
                 dataset: str, values: dict[str, float | None], notes: list[str], at: datetime,
                 version: str, reference: str) -> Record:
    key = f"hicp:{coicop}:{geo}:{month}"
    return Record(
        record_id=f"{SOURCE_ID}:{key}:{version}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=key, vintage_key=version, native_order=None, available_at=at,
        availability=AvailabilityEvidence("exact", "source_declared_time", reference),
        payload_kind="hicp",
        payload={"release_code": entry["code"], "release": release, "month": month,
                 "coicop": coicop, "coicop_label": AGGREGATES[coicop], "coicop_published": published_code,
                 "geo": geo, "geo_label": geo_label, "annual_rate": values["annual_rate"],
                 "monthly_rate": values["monthly_rate"], "index": values["index"],
                 "index_base": "2015=100", "status": flags or None, "notes": notes or None,
                 "dataset": dataset, "version": version},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
    )


class _Cube:
    """A Eurostat JSON-stat 2.0 response: values by dimension codes."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.ids: list[str] = data["id"]
        self.sizes: list[int] = data["size"]
        self.dims = data["dimension"]
        self.values = data["value"]
        self.status = data.get("status") or {}
        self.coicop_dim = "coicop18" if "coicop18" in self.ids else "coicop"
        self.dataset = "prc_hicp_fpd" if self.coicop_dim == "coicop18" else "prc_hicp_fp"
        for name in ("unit", "release", "geo", "time", self.coicop_dim):
            if name not in self.ids:
                raise ValueError(f"dimension {name} missing")

    def labels(self, name: str) -> dict[str, str]:
        return dict(self.dims[name]["category"]["label"])

    def coicops(self) -> list[str]:
        return list(self.dims[self.coicop_dim]["category"]["index"])

    def value(self, **codes: str) -> tuple[float | None, str | None]:
        codes = {(self.coicop_dim if key == "coicop" else key): code for key, code in codes.items()}
        flat = 0
        for name, size in zip(self.ids, self.sizes, strict=True):
            index = self.dims[name]["category"]["index"]
            position = 0 if size == 1 and name not in codes else index.get(codes.get(name))
            if position is None:
                return None, None
            flat = flat * size + position
        value = self.values.get(str(flat))
        return (None if value is None else float(value)), self.status.get(str(flat))


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as error:      # pypdf raises many types for a cut or broken file
        raise ValueError(f"unreadable pdf: {type(error).__name__}") from error
    if not text.strip():
        raise ValueError("pdf has no text layer")
    return text
