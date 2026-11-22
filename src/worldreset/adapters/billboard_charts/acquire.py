"""Capture Billboard chart files from the utdata re-host's git history and write selection.json.

The re-host (github.com/utdata/rwd-billboard-data) scrapes billboard.com and commits the charts.
We read its git history, never billboard.com. Two routes, decided per chart week:

- ``data-scraped/<chart>/<year>/<week>.csv`` exists (2022 on): capture the file at every commit
  that changed it, so the Adapter can open each Billboard fix at its commit time.
- otherwise (earlier weeks): the week exists only in the combined ``data-out/<chart>-current.csv``,
  one copy. Capture that file once, at the current commit; the Adapter reads the week's rows.

The repository is cloned once without file contents (``--filter=blob:none``) under the git-ignored
``data/cache/``, only to list commits. Each file's bytes at a commit are downloaded from
raw.githubusercontent.com at that commit, about one request per second. No account or token is needed.

A selection names chart weeks, or a range of them:

    {"weeks": [{"chart": "hot-100", "chart_week": "2024-01-20"}]}
    {"charts": ["hot-100", "billboard-200"], "start_week": "2017-01-01", "end_week": "2026-08-31"}

``acquire`` returns, and writes as selection.json, the same weeks with their commits, which is
what the Adapter reads.
"""

from __future__ import annotations

import csv
import io
import subprocess
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from worldreset.adapters.capture import record_capture, write_selection

REPO = "https://github.com/utdata/rwd-billboard-data"
RAW = "https://raw.githubusercontent.com/utdata/rwd-billboard-data/{sha}/{path}"
CACHE = Path("data/cache/rwd-billboard-data")
CHARTS = ("hot-100", "billboard-200")
KNOWN_GAPS = {("hot-100", "2018-01-03")}      # missing from the re-host: the Adapter declares a Gap

# The small sample in samples/billboard-charts/: a Billboard 200 week with a ranking fix
# (#200 Metallica -> Olivia Rodrigo) and an MLK-holiday Hot 100 week with a title fix.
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


def _commits(repo: Path, path: str) -> list[tuple[str, str]]:
    """(full sha, commit time in UTC) of every commit that changed ``path``, oldest first."""
    lines = _git(repo, "log", "--format=%H %cI", "--", path).split()
    pairs = [(lines[i], lines[i + 1]) for i in range(0, len(lines), 2)]
    return [(sha, datetime.fromisoformat(when).astimezone(UTC).isoformat().replace("+00:00", "Z"))
            for sha, when in reversed(pairs)]


def _weeks(repo: Path, selection: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The (chart, chart_week) pairs the selection names, in order."""
    if "weeks" in selection:
        return [(w["chart"], w["chart_week"]) for w in selection["weeks"]]
    start, end = selection["start_week"], selection["end_week"]
    out = []
    for chart in selection.get("charts", CHARTS):
        # Billboard's own list of chart dates, including odd ones like 2018-01-03.
        body = _download(RAW.format(sha=_git(repo, "rev-parse", "HEAD").strip(),
                                    path=f"data-out/{chart}-current.csv"))
        dates = {row["chart_week"] for row in csv.DictReader(io.StringIO(body.decode("utf-8-sig")))}
        dates |= {week for c, week in KNOWN_GAPS if c == chart}
        out += [(chart, week) for week in sorted(dates) if start <= week <= end]
    return out


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture every file the selection's weeks need and write the Adapter's selection.json."""
    repo = clone()
    head = _git(repo, "rev-parse", "HEAD").strip()
    head_time = _commits(repo, "data-out")[-1][1]
    scraped = set(_git(repo, "ls-tree", "-r", "--name-only", head, "data-scraped").split())
    now = datetime.now(UTC)
    weeks = []
    for chart, week in _weeks(repo, selection):
        if chart not in CHARTS:
            raise ValueError(f"unknown chart {chart!r}")
        entry: dict[str, Any] = {"chart": chart, "chart_week": week, "commits": []}
        weeks.append(entry)
        if (chart, week) in KNOWN_GAPS:
            continue
        path = f"data-scraped/{chart}/{week[:4]}/{week}.csv"
        if path in scraped:
            history = _commits(repo, path)
        else:                                   # before 2022: the combined file, one copy
            path, history = f"data-out/{chart}-current.csv", [(head, head_time)]
        for sha, committed_at in history:
            name = week if path.startswith("data-scraped") else "current"
            filename = f"{chart}/{name}@{sha[:7]}.csv"
            url = RAW.format(sha=sha, path=path)
            record_capture(raw_root, filename, url, _download(url), captured_at=now,
                           content_type="text/csv")
            entry["commits"].append({"commit": sha[:7], "committed_at": committed_at,
                                     "filename": filename})
    resolved = {"weeks": weeks}
    write_selection(raw_root, resolved)
    return resolved