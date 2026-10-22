"""Inventory full Git mirrors, rename-aware first-parent changes and every license blob.

Run: uv run python -m worldreset.adapters._flusight.inventory data/raw/flusight
The first-parent chain is the default branch at acquisition, not all branches' visibility.
"""

import json
import subprocess
import sys
from pathlib import Path

base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/raw/flusight")
for repo in sorted((base / "repos").glob("*.git")):

    def git(*a, repo=repo):
        return subprocess.check_output(
            ["git", "-c", "diff.renameLimit=100000", "--git-dir=" + str(repo), *a]
        )

    try:
        head = git("rev-parse", "HEAD").decode().strip()
    except subprocess.CalledProcessError:
        continue
    out = base / "inventory" / repo.stem
    out.mkdir(parents=True, exist_ok=True)
    raw = git(
        "log",
        "--first-parent",
        "--reverse",
        "--format=%x1e%H%x1f%cI",
        "--raw",
        "--no-abbrev",
        "-M",
        "-z",
        "HEAD",
    )
    licenses = {}
    changes = 0
    commits = []
    csvs = []
    with (out / "history.jsonl").open("w") as f:
        for order, part in enumerate(raw.split(b"\x1e")[1:]):
            tokens = part.split(b"\0")
            header = tokens.pop(0).decode().strip().split("\x1f")
            commit, time = header
            cs = []
            i = 0
            while i < len(tokens):
                h = tokens[i].strip()
                i += 1
                if not h:
                    continue
                if not h.startswith(b":"):
                    raise ValueError(h[:100])
                mode1, mode2, old, new, status = h[1:].decode().split()
                path = tokens[i].decode()
                i += 1
                previous = None
                if status[0] in "RC":
                    previous = path
                    path = tokens[i].decode()
                    i += 1
                c = {
                    "status": status,
                    "path": path,
                    "old_path": previous,
                    "old_blob": old,
                    "blob": new,
                }
                cs.append(c)
                changes += 1
                if new.strip("0") and (
                    "licen" in path.lower()
                    or "metadata" in path.lower()
                    and path.endswith((".txt", ".yml", ".yaml", ".json"))
                ):
                    licenses.setdefault(new, set()).add(path)
                if (
                    new.strip("0")
                    and path.endswith(".csv")
                    and (
                        path.startswith(("model-output/", "data-forecasts/", "model-forecasts/"))
                        or path[:4].isdigit()
                    )
                ):
                    csvs.append(dict(commit=commit, committer_time=time, order=order, **c))
            record = {"commit": commit, "committer_time": time, "order": order, "changes": cs}
            f.write(json.dumps(record) + "\n")
            commits.append(commit)
    (out / "forecast_changes.json").write_text(json.dumps(csvs))
    license_dir = out / "license-blobs"
    license_dir.mkdir(exist_ok=True)
    for oid, path in licenses.items():
        (license_dir / oid).write_bytes(git("cat-file", "blob", oid))
    (out / "license-index.json").write_text(json.dumps({k: sorted(v) for k, v in licenses.items()}, indent=2))
    report = {
        "repo": repo.stem,
        "head": head,
        "shallow": git("rev-parse", "--is-shallow-repository").decode().strip(),
        "first_parent_commits": len(commits),
        "all_commits": int(git("rev-list", "--all", "--count")),
        "file_changes": changes,
        "license_metadata_blobs": len(licenses),
        "forecast_changes": len(csvs),
    }
    (out / "summary.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)
