"""Bounded Adapter for the ``shash42/forecast-news`` Parquet Source.

Each article is visible at the last moment of its capture day (the dataset's ``date``),
under the precise-replay time model: replay is exact to the day. ``date`` is the UTC day of
the article's own CC-NEWS capture (its WARC-Date), verified on 2026-10-06 against the WARC
records themselves (517 of 517 sampled articles). Pages
are captured a median 1.2 hours after the time they state, so about 91% of articles open on
their publication day (UTC) and the rest, mostly published just before UTC midnight, one day
later; none opens early. ``date_publish`` is the publisher's claim and never gates: it
disagrees with the page's own timestamp for one article in five. A verified download
earlier than the day end proves the bytes existed and wins.

A day file cut to a sample (as in ``samples/forecast-news/``) is listed in the manifest's
``subsample`` and names its own ``url``, the dataset file it was cut from plus the cut: the run
lists the capture under that URL, never one that serves other bytes, and records the day as a
Gap (``day_file_subsampled``), since it holds only some of the day's articles.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pyarrow.parquet as pq
from pyarrow import ArrowException

from worldreset.adapters.capture import load_listed_capture
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record, require_utc
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "forecast-news"
ARCHETYPE = "dated_document_stream"
# v3: license_tag names the dataset's license. v4: a manifest file's own url; a cut day is a Gap.
ADAPTER_VERSION = "forecast-news-v4"
RULE_VERSION = "capture-day-end-v2"
# The zone of `date`: all 517 articles found in eight CC-NEWS WARC segments (six straddling a UTC
# midnight) sit in the partition of their UTC capture day, which no other zone explains.
DATE_ZONE = "UTC"
DATE_ZONE_EVIDENCE = "cc-news-warc-date-utc-day:verified-2026-10-06"
# The basis of reuse: the Hugging Face dataset is public, ungated and tagged Apache-2.0 by its
# uploader; it packages Common Crawl CC-NEWS captures, whose text stays its publishers', so every
# use credits CC-NEWS and keeps each article's publisher and URL (see the card).
LICENSE_TAG = "shash42-forecast-news:apache-2.0:credit-CC-NEWS-keep-publisher-url"
DATASET_URL = "https://huggingface.co/datasets/shash42/forecast-news"
REQUIRED_COLUMNS = {"id", "title", "source", "date", "date_publish", "url", "content"}


@dataclass(frozen=True)
class NewsSelection:
    start_day: date
    end_day: date
    source_local_zone: str | None = None
    zone_evidence: str | None = None

    def __post_init__(self) -> None:
        if self.end_day < self.start_day:
            raise ValueError("end_day must not precede start_day")
        if self.source_local_zone:
            if not self.zone_evidence:
                raise ValueError("a Source-local zone needs a source evidence reference")
            ZoneInfo(self.source_local_zone)

    @classmethod
    def from_mapping(cls, selection: Mapping[str, Any]) -> NewsSelection:
        """The ``selection.json`` form: ISO days plus the optional zone and its evidence."""
        return cls(date.fromisoformat(str(selection["start_day"])),
                   date.fromisoformat(str(selection["end_day"])),
                   selection.get("source_local_zone"), selection.get("zone_evidence"))

    def days(self) -> list[date]:
        return [
            self.start_day + timedelta(days=offset)
            for offset in range((self.end_day - self.start_day).days + 1)
        ]


def _utc_instant(value: str) -> datetime:
    return require_utc(datetime.fromisoformat(value), "capture time")


def _capture_day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return None  # A wall-clock datetime is not the Source's documented day field.
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _clean_text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


class ForecastNewsAdapter:
    """Turn a declared daily slice into immutable article Records and explicit gaps."""

    def __init__(self, raw_root: Path, selection: NewsSelection | Mapping[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = (selection if isinstance(selection, NewsSelection)
                          else NewsSelection.from_mapping(selection))

    def run(self, *, run_id: str) -> AdapterRun:
        days = self.selection.days()
        selection = {
            "start_day": self.selection.start_day.isoformat(),
            "end_day": self.selection.end_day.isoformat(),
            "source_local_zone": self.selection.source_local_zone,
            "zone_evidence": self.selection.zone_evidence,
            "availability_mode": "capture_day_end",
        }
        # A news day holds an unknown number of articles, so no Record count is expected.
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=selection,
                               discovery_cursor=days[-1].isoformat())
        # A declared zone overrides the verified one (for a corpus built differently).
        zone = self.selection.source_local_zone or DATE_ZONE
        zone_evidence = self.selection.zone_evidence or DATE_ZONE_EVIDENCE
        # The selection is one contiguous window of capture days: each Gap below names its day.
        recorder.window({day.isoformat(): end_of_day(day, zone) for day in days})

        manifest_path = self.raw_root / "_manifest.json"
        try:
            manifest_bytes = manifest_path.read_bytes()
            manifest = json.loads(manifest_bytes)
            files = {item["path"]: item for item in manifest["files"]}
            captured_at = _utc_instant(manifest["download_finished_utc"])
            revision = str(manifest["revision"])
            manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
            # Day files cut to a sample, by path: each holds only some of its day's rows.
            subsampled = {entry["path"] for entry in (manifest.get("subsample") or {}).get("files", [])}
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            recorder.gap("_manifest.json", f"invalid_capture_manifest:{type(exc).__name__}",
                         time_range=(selection["start_day"], selection["end_day"]))
            return recorder.finish()

        # Articles by their native id: the conflicting-duplicate rule applies across the selection.
        articles = recorder.native_copies()
        for day in days:
            rel = f"{day:%Y/%m/%d}/articles_b0000.parquet"
            path = self.raw_root / rel
            item = files.get(rel)
            if item is None or not path.is_file():
                recorder.gap(rel, "expected_artifact_missing",
                             time_range=(day.isoformat(), day.isoformat()))
                continue
            try:
                # A file's own url names where its bytes come from; a cut file must name the cut,
                # so the dataset's URL is never listed with bytes it does not serve.
                url = item.get("url")
                if url is None and rel in subsampled:
                    raise ValueError("a day file cut to a sample needs its own url naming the cut")
                if url is not None and not isinstance(url, str):
                    raise ValueError("a file's url must be a string")
                # Verified against the bulk manifest's digest and size, not a per-file sidecar.
                artifact = recorder.capture(load_listed_capture(
                    self.raw_root, rel, url=url or f"{DATASET_URL}/resolve/{revision}/{rel}",
                    sha256=item["sha256"], size=item["bytes"], captured_at=captured_at))
                file_sha256 = artifact.sha256
                parquet = pq.ParquetFile(path)
                if not REQUIRED_COLUMNS.issubset(parquet.schema_arrow.names):
                    raise ValueError("missing required Parquet columns")
            except (OSError, KeyError, TypeError, ValueError, ArrowException) as exc:
                recorder.gap(rel, f"invalid_artifact:{exc}",
                             time_range=(day.isoformat(), day.isoformat()))
                continue
            if rel in subsampled:
                # The rows left out are not Records; the Gap keeps the frontier from claiming the
                # day, and its locator, the cut's URL, says how much of the day is here.
                recorder.gap(artifact.url, "day_file_subsampled",
                             time_range=(day.isoformat(), day.isoformat()))

            file_row_index = 0
            for batch in parquet.iter_batches(batch_size=2048):
                for row in batch.to_pylist():
                    file_row_index += 1
                    source_row = row.get("id")
                    locator = f"{rel}#row={file_row_index}"
                    row_day = _capture_day(row.get("date"))
                    title = _clean_text(row.get("title"))
                    body = _clean_text(row.get("content"))
                    publisher = _clean_text(row.get("source"))
                    url = _clean_text(row.get("url"))
                    if row_day != day or not isinstance(source_row, str) or not source_row.strip():
                        reason = "capture_day_mismatch_or_invalid" if row_day else "invalid_native_identity_or_day"
                    elif not body:
                        reason = "article_body_missing"
                    elif not publisher or not url:
                        reason = "publisher_or_url_missing"
                    else:
                        reason = None
                    if reason:
                        recorder.raw_only_row(locator, reason,
                                              time_range=(day.isoformat(), day.isoformat()))
                        continue

                    article_id = source_row.strip()
                    # Source IDs identify articles; no native edit order is documented for this corpus.
                    fingerprint = hashlib.sha256(json.dumps(row, sort_keys=True, default=str,
                                                             ensure_ascii=False).encode()).hexdigest()

                    # Last moment of the capture day; an earlier verified download is a tighter bound.
                    day_end = end_of_day(day, zone)
                    if captured_at < day_end:
                        available_at = captured_at
                        availability = AvailabilityEvidence(
                            "exact", "exact_payload_capture",
                            f"{rel}#sha256={file_sha256};manifest_sha256={manifest_sha256}",
                        )
                    else:
                        available_at = day_end
                        availability = AvailabilityEvidence(
                            "day", "source_declared_time",
                            f"{rel}#date={day.isoformat()};zone={zone_evidence}",
                            zone,
                        )
                    published_claim = row.get("date_publish")
                    payload = {
                        "title": title, "text": body, "publisher": publisher, "url": url,
                        "authors": row.get("authors") or [],
                        "description": row.get("description"),
                        "claimed_published_on": (
                            published_claim.isoformat()
                            if isinstance(published_claim, date) else published_claim
                        ),
                        "capture_day": day.isoformat(),
                    }
                    record = Record(
                        record_id=f"{SOURCE_ID}:{article_id}", source_id=SOURCE_ID,
                        archetype=ARCHETYPE, logical_key=article_id, vintage_key="source-row",
                        native_order=None, available_at=available_at, availability=availability,
                        payload_kind="text", payload=payload,
                        provenance={"raw_locator": rel, "raw_sha256": file_sha256,
                                    "row_id": article_id, "dataset_revision": revision,
                                    "acquired_at": captured_at.isoformat()},
                        license_tag=LICENSE_TAG,
                    )
                    articles.add(article_id, fingerprint, record,
                                 time_range=(day.isoformat(), day.isoformat()))

        for record in articles.kept():
            recorder.record(record)
        return recorder.finish(extras={
            "rule_version": RULE_VERSION, "dataset_revision": revision,
            "manifest_sha256": manifest_sha256, "capture_finished_utc": captured_at.isoformat(),
        })
