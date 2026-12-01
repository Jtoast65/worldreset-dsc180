"""The Adapter both Indeed Hiring Lab Sources run: each commit's files, as versions of their rows.

The selection is what ``history.acquire_history`` resolved: the first-parent commits of the
repository's default branch, oldest first, each with the tracked files it added, changed or
deleted. A Source supplies ``read_file(path, text)``: the rows of one file, each a
``(key, payload)`` pair whose key names one observation (country, series, date) and whose payload
holds its printed values.

The walk keeps the latest printed values of every key. A row is a new Record (a version) when its
key is new or its compared values differ from that latest print; an unchanged row makes nothing.
So a file deleted and added again unchanged in a later commit (``job_postings_tracker`` on
2021-03-09), a file renamed with the same rows, or a file moved to another column name with the
same numbers, makes no version, while a history rewrite (18 in ``job_postings_tracker``) makes one
for every value it changed. A deleted file ends its series: its rows stay as last printed and no
tombstone hides them. Every Record opens at its commit's time (``committed_at``).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

ReadFile = Callable[[str, str], Iterable[tuple[str, dict[str, Any]]]]


def csv_rows(text: str) -> tuple[list[str], list[dict[str, str]]]:
    """A CSV file's header and its rows by header name (a UTF-8 byte-order mark is dropped)."""
    reader = csv.DictReader(io.StringIO(text.removeprefix("﻿")))
    rows = list(reader)
    if not reader.fieldnames:
        raise ValueError("empty file")
    if any(None in row or None in row.values() for row in rows):
        raise ValueError("a row's number of cells differs from the header's")
    return list(reader.fieldnames), rows


def number(text: str) -> float | None:
    """A printed value as a float; an empty cell or NA is None."""
    text = text.strip()
    return None if text in ("", "NA", "NaN", "nan") else float(text)


class TrackerAdapter:
    """Turns a resolved selection into versions of the tracked files' rows (module docstring)."""

    SOURCE_ID: str
    ARCHETYPE = "numeric_releases"
    ADAPTER_VERSION: str
    LICENSE_TAG: str
    COMPARED: tuple[str, ...]           # the payload fields whose change makes a new version

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.web = self.selection["repository"].rstrip("/")

    def read_file(self, path: str, text: str) -> Iterable[tuple[str, dict[str, Any]]]:
        raise NotImplementedError

    def run(self, *, run_id: str) -> AdapterRun:
        commits = sorted(self.selection["commits"], key=lambda item: item["committed_at"])
        last = commits[-1]["commit"][:7] if commits else None
        recorder = RunRecorder(self.SOURCE_ID, self.ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root,
                               discovery_cursor=last)
        windowed = "start_day" in self.selection
        if windowed:
            start = date.fromisoformat(self.selection["start_day"])
            end = date.fromisoformat(self.selection["end_day"])
            recorder.window({(start + timedelta(n)).isoformat(): end_of_day(start + timedelta(n), "UTC")
                             for n in range((end - start).days + 1)})
        # A selection may keep only some countries' rows (the AI tracker's sample: its files
        # hold every country in one file).
        countries = set(self.selection.get("countries", []))
        latest: dict[str, tuple[Any, ...]] = {}
        for commit in commits:
            this_commit: dict[str, tuple[Any, ...]] = {}
            when = datetime.fromisoformat(commit["committed_at"]).astimezone(UTC)
            period = when.date().isoformat() if windowed else None
            for item in commit["files"]:
                if item["status"] == "D":
                    continue            # the file's series end; its rows stay as last printed
                try:
                    capture = recorder.load(item["filename"])
                    rows = self._rows(item["path"], capture.path.read_bytes().decode("utf-8"))
                    if countries:
                        rows = {key: payload for key, payload in rows.items()
                                if payload["country"] in countries}
                except (OSError, ValueError, KeyError) as error:     # UnicodeDecodeError is a ValueError
                    recorder.gap(item.get("filename"), f"file_unreadable:{type(error).__name__}:{error}",
                                 period=period)
                    continue
                url = f"{self.web}/blob/{commit['commit']}/{item['path']}"
                evidence = AvailabilityEvidence(
                    "exact", "direct_public_time",
                    f"{self.web}/commit/{commit['commit']}#first-parent-committed_at="
                    f"{commit['committed_at']};file={item['path']};sha256={capture.sha256}")
                clash = sorted(key for key, payload in rows.items() if key in this_commit
                               and this_commit[key] != self._compared(payload))
                if clash:
                    # Two files of one commit print one observation differently: neither is read.
                    recorder.gap(item["filename"], f"rows_disagree_with_another_file:{clash[0]}",
                                 period=period)
                    continue
                for key, payload in rows.items():
                    compared = this_commit[key] = self._compared(payload)
                    if latest.get(key) == compared:
                        continue
                    latest[key] = compared
                    sha = commit["commit"][:7]
                    recorder.record(Record(
                        record_id=f"{self.SOURCE_ID}:{key}:{sha}", source_id=self.SOURCE_ID,
                        archetype=self.ARCHETYPE, logical_key=key, vintage_key=sha,
                        native_order=commit["committed_at"], available_at=when,
                        availability=evidence,
                        payload={**payload, "commit": sha, "committed_at": commit["committed_at"],
                                 "file": item["path"], "url": url},
                        payload_kind="observation",
                        provenance=capture.as_provenance(), license_tag=self.LICENSE_TAG))
        return recorder.finish()

    def _compared(self, payload: dict[str, Any]) -> tuple[Any, ...]:
        return tuple(payload.get(name) for name in self.COMPARED)

    def _rows(self, path: str, text: str) -> dict[str, dict[str, Any]]:
        """One file's rows by key; a key printed twice with different values fails the file."""
        rows: dict[str, dict[str, Any]] = {}
        for key, payload in self.read_file(path, text):
            if key in rows and rows[key] != payload:
                raise ValueError(f"{key} is printed twice with different values")
            rows[key] = payload
        return rows
