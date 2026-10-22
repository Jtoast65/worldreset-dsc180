"""Resumable S3 raw acquisition; LastModified never gates Record visibility."""

import concurrent.futures
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/raw/flusight/s3")
listing = json.loads((base / "objects.json").read_text())


def download(x):
    key = x["Key"]
    p = base / "objects" / key
    if ".." in Path(key).parts or key.startswith("/"):
        raise ValueError("unsafe key")
    p.parent.mkdir(parents=True, exist_ok=True)
    if key.endswith("/"):
        return None
    if not p.exists() or p.stat().st_size != int(x["Size"]):
        tmp = p.with_name(p.name + ".part")
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "2",
                "--max-time",
                "120",
                "https://cdcepi-flusight-forecast-hub.s3.amazonaws.com/" + quote(key, safe="/"),
                "-o",
                str(tmp),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        if tmp.stat().st_size != int(x["Size"]):
            raise ValueError("size mismatch " + key)
        tmp.replace(p)
    data = p.read_bytes()
    etag = x["ETag"].strip('"')
    if "-" not in etag and hashlib.md5(data).hexdigest() != etag:
        raise ValueError("ETag mismatch " + key)
    return {
        **x,
        "sha256": hashlib.sha256(data).hexdigest(),
        "captured_at": datetime.now(UTC).isoformat(),
    }


failures = []
done = []
with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
    tasks = {pool.submit(download, x): x for x in listing["objects"]}
    for f in concurrent.futures.as_completed(tasks):
        try:
            v = f.result()
            if v:
                done.append(v)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            failures.append({"key": tasks[f]["Key"], "error": str(exc)})
        if (len(done) + len(failures)) % 500 == 0:
            print("objects", len(done), "failures", len(failures), flush=True)
(base / "download-manifest.json").write_text(
    json.dumps({"objects": done, "failures": failures}, indent=2)
)
print("DONE", len(done), "FAILURES", len(failures), flush=True)
