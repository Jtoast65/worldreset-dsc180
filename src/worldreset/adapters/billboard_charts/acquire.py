"""Acquire the inputs utdata combines into its rolling Billboard charts.

Selections name individual chart weeks or a range. Each resolved week lists
immutable captures in chronological order. Historical weeks share the two
previous_archive.csv files. Weekly scrapes have their own correction history.
"""

from __future__ import annotations

import csv
import re
import subprocess
import time
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

import httpx

from worldreset.adapters.billboard_charts.adapter import CHARTS, KNOWN_GAPS
from worldreset.adapters.capture import load_capture, record_capture, write_selection

REPO = "https://github.com/utdata/rwd-billboard-data"
RAW = "https://raw.githubusercontent.com/utdata/rwd-billboard-data/{sha}/{path}"
CACHE = Path("data/cache/rwd-billboard-data")
WEEKLY_PATH = re.compile(
    r"(?:data-scraped/(hot-100|billboard-200)|data-download/hot100-scraped)"
    r"/\d{4}/(\d{4}-\d{2}-\d{2})\.csv"
)

SAMPLE: dict[str, Any] = {"weeks": [
    {"chart": "billboard-200", "chart_week": "2023-12-09"},
    {"chart": "hot-100", "chart_week": "2024-01-20"},
]}


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.decode('utf-8', 'replace')}")
    return result.stdout.decode("utf-8")


def _download(url: str) -> bytes:
    """One raw file, retried once; about one request per second."""
    for attempt in (1, 2):
        try:
            time.sleep(1)
            response = httpx.get(url, timeout=120, follow_redirects=True,
                                 headers={"User-Agent": "WorldReset-research/0.1 (source archive capture)"})
            response.raise_for_status()
            return response.content
        except httpx.HTTPError:
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


def clone(cache: Path = CACHE) -> Path:
    """A history-only clone of the re-host, updated to its latest commit."""
    if not (cache / ".git").exists() and not (cache / "HEAD").exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--filter=blob:none", "--no-checkout", "--quiet",
                        REPO, str(cache)], check=True)
    else:
        _git(cache, "fetch", "--quiet", "origin")
        _git(cache, "reset", "--soft", "--quiet", "origin/HEAD")
    return cache


class Revision(NamedTuple):
    sha: str
    committed_at: str
    path: str
    blob: str


def _histories(repo: Path) -> dict[tuple[str, str], list[Revision]]:
    """Index versions of each weekly file and historical archive in a single Git walk."""
    histories: dict[tuple[str, str], list[Revision]] = defaultdict(list)
    archives = {f"data-scraped/{chart}/previous_archive.csv": chart for chart in CHARTS}
    lines = _git(repo, "log", "--reverse", "--format=@%H %cI", "--raw", "--no-abbrev",
                 "--no-renames", "--diff-filter=AM", "HEAD", "--",
                 "data-scraped", "data-download/hot100-scraped")
    for line in lines.splitlines():
        if line.startswith("@"):
            sha, when = line[1:].split()
            committed = datetime.fromisoformat(when).astimezone(UTC).isoformat().replace("+00:00", "Z")
        elif line.startswith(":"):
            change, path = line.split("\t")
            if path in archives:
                key = archives[path], "previous_archive"
            elif match := WEEKLY_PATH.fullmatch(path):
                key = match[1] or "hot-100", match[2]
            else:
                continue
            blob = change.split()[3]
            history = histories[key]
            # The 2022 move copied weekly blobs, sometimes in the same commit
            # as a real correction under the old path. Keep the correction once.
            if not history or history[-1].blob != blob:
                history.append(Revision(sha, committed, path, blob))
    return histories


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Retain the exact bytes once and use the same captures for discovery and replay."""
    histories = _histories(clone())

    @cache
    def retain(chart: str, name: str, rev: Revision) -> dict[str, str]:
        filename = f"{chart}/{name}@{rev.sha[:7]}.csv"
        if (raw_root / filename).is_file():
            load_capture(raw_root, filename)
        else:
            url = RAW.format(sha=rev.sha, path=rev.path)
            record_capture(raw_root, filename, url, _download(url), captured_at=datetime.now(UTC),
                           content_type="text/csv")
        return {"commit": rev.sha[:7], "committed_at": rev.committed_at, "filename": filename}

    if "weeks" in selection:
        pairs = [(w["chart"], w["chart_week"]) for w in selection["weeks"]]
    else:
        pairs = []
        for chart in selection.get("charts", CHARTS):
            if chart not in CHARTS:
                raise ValueError(f"unknown chart {chart!r}")
            dates = {week for c, week in histories if c == chart and week != "previous_archive"}
            dates.update(week for c, week in KNOWN_GAPS if c == chart)
            for rev in histories[chart, "previous_archive"]:
                filename = retain(chart, "previous_archive", rev)["filename"]
                with (raw_root / filename).open(encoding="utf-8-sig", newline="") as stream:
                    dates.update(row["chart_week"] for row in csv.DictReader(stream))
            pairs.extend((chart, week) for week in sorted(dates)
                         if selection["start_week"] <= week <= selection["end_week"])

    weeks = []
    for chart, week in pairs:
        if chart not in CHARTS:
            raise ValueError(f"unknown chart {chart!r}")
        name = week if (chart, week) in histories else "previous_archive"
        commits = ([] if (chart, week) in KNOWN_GAPS else
                   [retain(chart, name, rev) for rev in histories[chart, name]])
        weeks.append({"chart": chart, "chart_week": week, "commits": commits})
    resolved = {"weeks": weeks}
    write_selection(raw_root, resolved)
    return resolved
