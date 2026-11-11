"""Capture the Wayback copies of CBO's 51118 workbooks; write selection.json (see _cbo/acquire.py).

Run where web.archive.org answers (it refuses cloud hosts), e.g. on a laptop:

    uv run python scripts/acquire-samples.py --source cbo-projections-archive-budget --raw-root samples
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._cbo.acquire import acquire_family

# The sample: both copies of 51118-2019-08, the August 2019 file and the one CBO reposted on
# September 24, 2019 ("On September 24, 2019, CBO reposted the file again"), which changed Table 1-1.
SAMPLE: dict[str, Any] = {"family": "51118", "files": [{
    "vintage": "2019-08",
    "url": "https://www.cbo.gov/system/files/2019-08/51118-2019-08-budgetprojections.xlsx",
    "report": {"title": "An Update to the Budget and Economic Outlook: 2019 to 2029", "day": "2019-08-21"},
    "timestamps": ["20190903135617", "20190930185047"]}]}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    return acquire_family(raw_root, selection, "51118", contact_email=contact_email)
