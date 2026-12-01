"""Walk a public GitHub repository's default branch commit by commit and capture changed files.

``first_parent_commits`` lists the commits of ``git log --first-parent`` on the branch, oldest
first, each with the time it reached the branch and the files it changed against its first
parent. On a branch that takes pull requests, the first-parent line holds the merge commits: the
commits of a pull request's own branch are made hours (up to 167 h in ``job_postings_tracker``)
before the merge publishes them, so they are never walked. A merge commit's committer time is
the merge; a commit pushed straight to the branch has its own committer time. That time is what
both Sources open a file's rows at.

The clone is history only (``--filter=blob:none``): listing commits and blob ids needs no file
contents, and each changed file is downloaded at its commit from raw.githubusercontent.com.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, NamedTuple

import httpx

from worldreset.adapters.capture import load_capture, record_capture

RAW = "https://raw.githubusercontent.com/{owner}/{repo}/{sha}/{path}"
_USER_AGENT = {"User-Agent": "WorldReset-research/0.1 (source archive capture)"}


class Change(NamedTuple):
    status: str         # "A" added, "M" modified, "D" deleted (renames are listed as D and A)
    path: str
    blob: str           # the file's blob id after the commit (all zeros when deleted)


class Commit(NamedTuple):
    sha: str
    committed_at: datetime      # UTC
    changes: tuple[Change, ...]


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.decode('utf-8', 'replace')}")
    return result.stdout.decode("utf-8")


def clone(url: str, cache: Path) -> Path:
    """A history-only clone of ``url`` under ``cache``, fetched up to the remote's latest commit."""
    if not (cache / "HEAD").exists() and not (cache / ".git").exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--filter=blob:none", "--no-checkout", "--quiet", url,
                        str(cache)], check=True)
    else:
        _git(cache, "fetch", "--quiet", "origin")
    return cache


def first_parent_commits(repo: Path, branch: str) -> list[Commit]:
    """Every commit on the first-parent line of ``origin/<branch>``, oldest first, with the files
    it changed against its first parent (a merge commit's diff is the whole pull request)."""
    out = _git(repo, "log", f"origin/{branch}", "--first-parent", "--reverse",
               "--diff-merges=first-parent", "--format=@%H %cI", "--raw", "--no-abbrev",
               "--no-renames")
    commits: list[Commit] = []
    sha, when, changes = None, None, []
    for line in out.splitlines():
        if line.startswith("@"):
            if sha is not None:
                commits.append(Commit(sha, when, tuple(changes)))
            sha, stamp = line[1:].split()
            when, changes = datetime.fromisoformat(stamp).astimezone(UTC), []
        elif line.startswith(":"):
            meta, path = line.split("\t", 1)
            parts = meta.split()
            changes.append(Change(parts[4][0], path, parts[3]))
    if sha is not None:
        commits.append(Commit(sha, when, tuple(changes)))
    return commits


def _download(url: str) -> bytes:
    """One raw file, about one request a second, retried once."""
    for attempt in (1, 2):
        try:
            time.sleep(1)
            response = httpx.get(url, timeout=120, follow_redirects=True, headers=_USER_AGENT)
            response.raise_for_status()
            return response.content
        except httpx.HTTPError:
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


def acquire_history(raw_root: Path, selection: Mapping[str, Any], *, repository: str,
                    branch: str, cache: Path,
                    wanted: Callable[[str], bool]) -> dict[str, Any]:
    """Capture every file ``wanted`` accepts at each first-parent commit that adds or changes it,
    and return the resolved selection (the Adapter's input).

    ``selection`` names either ``commits`` (sha prefixes, the sample) or a ``start_day`` and
    ``end_day`` (UTC days of the commit times, the backfill). A deleted file is listed with its
    commit (status ``D``) and captures nothing.
    """
    raw_root = Path(raw_root)
    owner, repo = repository.rstrip("/").split("/")[-2:]
    commits = first_parent_commits(clone(repository, cache), branch)
    only = [str(prefix) for prefix in selection.get("commits", [])]
    start = date.fromisoformat(selection["start_day"]) if "start_day" in selection else None
    end = date.fromisoformat(selection["end_day"]) if "end_day" in selection else None
    if not only and (start is None or end is None):
        raise ValueError("a selection names commits, or a start_day and an end_day")
    listed = []
    for commit in commits:
        if only and not any(commit.sha.startswith(prefix) for prefix in only):
            continue
        if not only and not start <= commit.committed_at.date() <= end:
            continue
        files = []
        for change in commit.changes:
            if not wanted(change.path):
                continue
            entry: dict[str, Any] = {"path": change.path, "status": change.status}
            if change.status != "D":
                filename = f"{change.path}@{commit.sha[:7]}"
                if (raw_root / filename).is_file():
                    load_capture(raw_root, filename)
                else:
                    url = RAW.format(owner=owner, repo=repo, sha=commit.sha, path=change.path)
                    record_capture(raw_root, filename, url, _download(url),
                                   captured_at=datetime.now(UTC), content_type="text/csv")
                entry["filename"] = filename
            files.append(entry)
        if files:
            listed.append({"commit": commit.sha,
                           "committed_at": commit.committed_at.isoformat().replace("+00:00", "Z"),
                           "files": files})
    if only and len(listed) != len(only):
        found = {item["commit"][:7] for item in listed}
        raise ValueError(f"commits not on the first-parent line of {branch} or changing no "
                         f"tracked file: {sorted(p for p in only if p[:7] not in found)}")
    return {"repository": repository, "branch": branch,
            **({"commits_named": only} if only else
               {"start_day": start.isoformat(), "end_day": end.isoformat()}),
            "commits": listed}
