"""Capture the Wayback copies of CBO's 51118 workbooks and their reports' pages; write
selection.json (see _cbo/acquire.py).

Run where web.archive.org answers (it refuses some cloud hosts):

    uv run python scripts/acquire-samples.py --source cbo-projections-archive-budget --raw-root samples
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._cbo.acquire import acquire_family

# The sample: 51118-2020-03 (tables numbered 1 to 4, "adjusted" sheets, the report of
# 2020-03-19 its Contents sheet names), 51118-2021-02 (a note of 2021-03-11 restoring Table 1-6,
# the day the file was re-uploaded) and 51118-2023-05 (tables 1 to 5, and a later copy whose note
# of 2023-10-16 corrects Supplemental Table 2). Their document properties name no one; the files
# of 2017-2020 and 2023-02 and 2025-01 name their authors, so 51118-2019-08 (the repost of
# 2019-09-24) is in the backfill only.
SAMPLE: dict[str, Any] = {"vintages": ["2020-03", "2021-02", "2023-05"], "listed_to": "20261113"}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """``contact_email`` is unused: the Archive asks for none."""
    del contact_email
    return acquire_family(raw_root, selection, "51118")
