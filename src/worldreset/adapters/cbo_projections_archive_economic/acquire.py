"""Capture the Wayback copies of CBO's 51135 workbooks; write selection.json (see _cbo/acquire.py).

Run where web.archive.org answers (it refuses cloud hosts), e.g. on a laptop:

    uv run python scripts/acquire-samples.py --source cbo-projections-archive-economic --raw-root samples
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._cbo.acquire import acquire_family

# The sample: the first copy of 51135-2017-01, the January 2017 Budget and Economic Outlook's file.
SAMPLE: dict[str, Any] = {"family": "51135", "files": [{
    "vintage": "2017-01",
    "url": "https://www.cbo.gov/sites/default/files/recurringdata/51135-2017-01-economicprojections.xlsx",
    "report": {"title": "The Budget and Economic Outlook: 2017 to 2027", "day": "2017-01-24"},
    "first_only": True}]}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    return acquire_family(raw_root, selection, "51135", contact_email=contact_email)
