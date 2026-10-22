"""Representative raw audit across repositories and years; never asserts full coverage."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from worldreset.adapters._flusight.adapter import normalise


def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/raw/flusight")
    report = []
    for inventory in sorted((base / "inventory").iterdir()):
        changes = json.loads((inventory / "forecast_changes.json").read_text())
        chosen = {}
        for c in changes:
            # This stratifies inspection; dates in filenames never establish availability.
            match = re.search(r"(20(?:1[7-9]|2[0-6]))", c["path"])
            if match:
                chosen.setdefault(match[1], c)
        for year, change in chosen.items():
            repo = base / "repos" / (inventory.name + ".git")
            data = subprocess.check_output(
                ["git", "--git-dir=" + str(repo), "cat-file", "blob", change["blob"]]
            )
            flags = Counter()
            values = {}
            rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))
            for row in rows:
                try:
                    p = normalise(
                        row,
                        {
                            "model": "audit",
                            "product": "native",
                            "forecast_key": Path(change["path"]).stem,
                        },
                    )
                    key = tuple(
                        (k, str(v)) for k, v in p.items() if k not in {"value", "native_row"}
                    )
                    if key in values:
                        flags[
                            "duplicate_row" if values[key] == p["value"] else "conflicting_row"
                        ] += 1
                    values[key] = p["value"]
                    if "\ufffd" in str(row):
                        flags["existing_replacement_character"] += 1
                except (ValueError, TypeError, AttributeError) as exc:
                    flags[str(exc)] += 1
            report.append(
                {
                    "repo": inventory.name,
                    "stratum": year,
                    "path": change["path"],
                    "commit": change["commit"],
                    "blob": change["blob"],
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "bytes": len(data),
                    "rows": len(rows),
                    "columns": list(rows[0]) if rows else [],
                    "flags": dict(flags),
                }
            )
    (base / "representative-audit.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                "files": len(report),
                "rows": sum(r["rows"] for r in report),
                "flagged_files": sum(bool(r["flags"]) for r in report),
            }
        )
    )


if __name__ == "__main__":
    main()
