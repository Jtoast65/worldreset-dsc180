"""Replay pinned Git blobs; keep whole captures and model license evidence."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import httpx

from worldreset.adapters.capture import record_capture, write_selection

REPOS = {
    "FluSight-forecasts": "cdcepi/FluSight-forecasts",
    "cdc-flusight-ensemble": "FluSightNetwork/cdc-flusight-ensemble",
    "Flusight-forecast-data": "cdcepi/Flusight-forecast-data",
    "FluSight-forecast-hub": "cdcepi/FluSight-forecast-hub",
}


def git(repo, *args):
    return subprocess.check_output(["git", "--git-dir=" + str(repo), *args])


def acquire_selection(raw_root, selection):
    raw_root = Path(raw_root)
    selected = dict(selection)
    selected["versions"] = []
    chains = {}
    for spec in selection["versions"]:
        version = dict(spec)
        repo = version["repo"]
        if repo not in REPOS:
            raise ValueError("repository outside approved acquisition list")
        mirror = Path(selection["repo_root"]) / (repo + ".git")
        if not mirror.exists():
            mirror.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    "git",
                    "clone",
                    "--mirror",
                    "https://github.com/" + REPOS[repo] + ".git",
                    str(mirror),
                ],
                check=True,
            )
        if git(mirror, "rev-parse", "--is-shallow-repository").strip() != b"false":
            raise ValueError("full history required")
        if repo not in chains:
            chains[repo] = set(git(mirror, 'rev-list', '--first-parent', 'HEAD').decode().splitlines())
        if version['commit'] not in chains[repo]:
            raise ValueError('version is not on the captured default-branch first-parent chain')
        body = git(mirror, "show", version["commit"] + ":" + version["path"])
        oid = git(mirror, "rev-parse", version["commit"] + ":" + version["path"]).decode().strip()
        if oid != version["blob"] or hashlib.sha256(body).hexdigest() != version["sha256"]:
            raise ValueError("pinned Git blob mismatch")
        url = (
            "https://github.com/"
            + REPOS[repo]
            + "/blob/"
            + version["commit"]
            + "/"
            + quote(version["path"])
        )
        record_capture(
            raw_root,
            version["filename"],
            url,
            body,
            captured_at=datetime.now(UTC),
            content_type="text/csv",
        )
        for license_file in version.get("license_captures", []):
            data = git(mirror, "show", version["commit"] + ":" + license_file["path"])
            license_url = (
                "https://github.com/"
                + REPOS[repo]
                + "/blob/"
                + version["commit"]
                + "/"
                + quote(license_file["path"])
            )
            if license_file.get("projection") == "license-only":
                data = (
                    b"\n".join(
                        line
                        for line in data.splitlines()
                        if re.match(rb"^license\s*:", line, re.IGNORECASE)
                    )
                    + b"\n"
                )
                license_url += "#projection=license-only"
            record_capture(
                raw_root, license_file["filename"], license_url, data, captured_at=datetime.now(UTC)
            )
        rule = version.get("availability", {})
        if rule.get("kind") == "github_verified":
            url = "https://api.github.com/repos/" + REPOS[repo] + "/commits/" + version["commit"]
            response = httpx.get(url, follow_redirects=True, timeout=60)
            response.raise_for_status()
            body = project_proof(response.json())
            record_capture(
                raw_root,
                rule["filename"],
                url + "#projection=verification-only",
                json.dumps(body, sort_keys=True).encode(),
                captured_at=datetime.now(UTC),
                content_type="application/json",
            )
        selected["versions"].append(version)
    write_selection(raw_root, selected)
    return selected


def project_proof(data):
    """Retain availability fields without personal contributor identities or changed-file data."""
    verification = data["commit"]["verification"]
    return {
        "sha": data["sha"],
        "commit": {
            "committer": {
                "name": "GitHub" if data["commit"]["committer"]["name"] == "GitHub" else "client",
                "date": data["commit"]["committer"]["date"],
            },
            "verification": {k: verification[k] for k in ("verified", "reason", "signature")},
        },
    }
