"""Exercise the real Adapter → Lance version → published-head path on tiny data, through the
generic scripts (``run-adapter.py`` and ``publish-source.py``)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from worldreset.storage.record_store import RecordStore

REPO = Path(__file__).resolve().parents[2]
CAPTURE = datetime(2026, 9, 29, 13, 46, 24, tzinfo=UTC)


def make_raw(root: Path) -> None:
    files = []
    for day, article_id in (("2026-08-01", "first"), ("2026-08-02", "second")):
        relative = f"{day.replace('-', '/')}/articles_b0000.parquet"
        file = root / relative
        file.parent.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist([{
            "id": article_id, "title": f"Synthetic {article_id}",
            "source": "example.test", "date": day, "date_publish": day,
            "url": f"https://example.test/{article_id}", "content": f"Body {article_id}",
        }]), file)
        files.append({"path": relative, "bytes": file.stat().st_size,
                      "sha256": hashlib.sha256(file.read_bytes()).hexdigest()})
    (root / "_manifest.json").write_text(json.dumps({
        "revision": "synthetic-revision", "download_finished_utc": CAPTURE.isoformat(),
        "files": files,
    }))


def test_publish_source_script_publishes_a_registered_source(tmp_path: Path) -> None:
    """The generic script, here on news: the selection from selection.json, then from a file."""
    raw, root = tmp_path / "raw", tmp_path / "store"
    raw.mkdir()
    make_raw(raw)
    (raw / "selection.json").write_text(json.dumps({"start_day": "2026-08-01", "end_day": "2026-08-01"}))
    later = tmp_path / "later.json"
    later.write_text(json.dumps({"start_day": "2026-08-02", "end_day": "2026-08-02"}))

    def run(script: str, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(REPO / "scripts" / script), "--source", "forecast-news",
                               "--raw-root", str(raw), *extra], check=False, capture_output=True, text=True,
                              env={**os.environ, "PYTHONPATH": str(REPO / "src")})

    dry = run("run-adapter.py", "--selection", str(later))
    assert json.loads(dry.stdout.splitlines()[0])["counts"]["emitted_records"] == 1
    refused = run("publish-source.py", "--data-root", str(root), "--run-id", "early", "--mode", "merge")
    assert refused.returncode != 0 and "use fresh first" in refused.stderr

    first = json.loads(run("publish-source.py", "--data-root", str(root), "--run-id", "day-one",
                           "--mode", "fresh").stdout)
    assert first["sources"]["forecast-news"]["segments_new"] == ["2026-08"]
    second = json.loads(run("publish-source.py", "--selection", str(later), "--data-root", str(root),
                            "--run-id", "day-two", "--mode", "merge").stdout)
    news = second["sources"]["forecast-news"]
    assert (news["mode"], news["record_count_in_run"], news["record_count"]) == ("merge", 1, 2)
    assert second["previous_environment_version"] == first["environment_version"]
    assert RecordStore(root).head() == second["environment_version"]
    assert RecordStore(root).browse(source_id="forecast-news", as_of=CAPTURE).total == 2
