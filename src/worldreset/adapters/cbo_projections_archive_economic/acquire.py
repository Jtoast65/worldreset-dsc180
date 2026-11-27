"""Capture the Wayback copies of CBO's 51135 workbooks and their reports' pages; write
selection.json (see _cbo/acquire.py).

Run where web.archive.org answers (it refuses some cloud hosts):

    uv run python scripts/acquire-samples.py --source cbo-projections-archive-economic --raw-root samples
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._cbo.acquire import acquire_family

# The sample: 51135-2020-01, whose first copy carries a note of 2020-02-04 naming no table (the
# whole file opens then), and 51135-2025-09, first captured five months after its report (it
# opens at that capture). Both workbooks' document properties name no one; most others do.
SAMPLE: dict[str, Any] = {"vintages": ["2020-01", "2025-09"], "listed_to": "20261113"}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """``contact_email`` is unused: the Archive asks for none."""
    del contact_email
    return acquire_family(raw_root, selection, "51135")
