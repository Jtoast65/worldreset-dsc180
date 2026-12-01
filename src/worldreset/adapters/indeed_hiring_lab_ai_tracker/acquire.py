"""Capture the AI tracker's files at each first-parent commit (see README.md).

``acquire`` lists the commits of ``hiring-lab/ai-tracker``'s ``main`` with ``git log
--first-parent`` on a history-only clone under ``data/cache/``, and downloads each tracked file
(``adapter.TRACKED``) at every commit that adds or changes it from raw.githubusercontent.com,
about one file a second. No account or contact is needed.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._indeed_hiring_lab.history import acquire_history
from worldreset.adapters.capture import write_selection
from worldreset.adapters.indeed_hiring_lab_ai_tracker.adapter import (
    BRANCH,
    MEASURES,
    REPOSITORY,
    TRACKED,
)

CACHE = Path("data/cache/ai-tracker")
# The sample: the first upload (2024-04-29, data to 2024-03-31) and the pull request that
# replaced it with data to 2024-04-30 (merged 2024-05-15), which revised earlier days.
# Each file holds every country, about 450 KB; the sample keeps the AI files and the Adapter
# reads only the US rows of them.
SAMPLE: dict[str, Any] = {"commits": ["963076f", "1202f32"], "measures": ["AI"],
                          "countries": ["US"]}
# The backfill: {"start_day": "2024-04-29", "end_day": "2026-08-31"}.


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the selected commits' tracked files and write selection.json. GitHub asks for no
    contact; ``contact_email`` is unused."""
    del contact_email
    measures = set(selection.get("measures", []))

    def wanted(path: str) -> bool:
        found = TRACKED.fullmatch(path)
        return found is not None and (not measures or MEASURES[found["measure"].lower()] in measures)

    resolved = acquire_history(raw_root, selection, repository=REPOSITORY, branch=BRANCH,
                               cache=CACHE, wanted=wanted)
    resolved.update({key: selection[key] for key in ("measures", "countries") if key in selection})
    write_selection(raw_root, resolved)
    return resolved
