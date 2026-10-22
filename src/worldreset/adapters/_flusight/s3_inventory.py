"""Resumable S3 raw acquisition; LastModified never gates Record visibility."""

import json
import subprocess
import sys
import xml.etree.ElementTree as E
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/raw/flusight/s3")
base.mkdir(exist_ok=True)
ns = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
token = None
items = []
i = 0
while True:
    i += 1
    q = {"list-type": "2"}
    if token:
        q["continuation-token"] = token
    p = base / f"list-{i:04d}.xml"
    url = "https://cdcepi-flusight-forecast-hub.s3.amazonaws.com/?" + urlencode(q)
    if not p.exists():
        subprocess.run(
            ["curl", "-fsSL", "--retry", "2", "--max-time", "60", url, "-o", str(p)], check=True
        )
    root = E.parse(p).getroot()
    for item in root.findall("s:Contents", ns):
        items.append(
            {
                k: item.findtext("s:" + k, namespaces=ns)
                for k in ["Key", "Size", "LastModified", "ETag"]
            }
        )
    token = root.findtext("s:NextContinuationToken", namespaces=ns)
    print("page", i, "objects", len(items), flush=True)
    if root.findtext("s:IsTruncated", namespaces=ns) == "false":
        break
    if not token:
        raise ValueError("missing pagination token")
(base / "objects.json").write_text(
    json.dumps(
        {
            "captured_at": datetime.now(UTC).isoformat(),
            "complete_listing": True,
            "pages": i,
            "objects": items,
        },
        indent=2,
    )
)
print("BYTES", sum(int(x["Size"]) for x in items), flush=True)
