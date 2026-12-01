"""Capture the job postings tracker's files at each first-parent commit (see README.md).

``acquire`` lists the commits of ``hiring-lab/job_postings_tracker``'s ``master`` with ``git log
--first-parent`` on a history-only clone under ``data/cache/``, and downloads each tracked file
(``adapter.TRACKED``) at every commit that adds or changes it from raw.githubusercontent.com,
about one file a second. ``countries`` and ``kinds`` narrow the files (the sample keeps the US
national ones). No account or contact is needed.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters._indeed_hiring_lab.history import acquire_history
from worldreset.adapters.capture import write_selection
from worldreset.adapters.indeed_hiring_lab_job_postings.adapter import BRANCH, REPOSITORY, TRACKED

CACHE = Path("data/cache/job_postings_tracker")
# The sample: the US national files at the first old-method commit (2020-06-10), its revision a
# week later (2020-06-18), the move to YoY_postings_trend_ratio (2020-07-21), the first index file
# (2021-02-04, a pull request merged 2021-02-04 whose own commits are older) and the week after it (2021-02-10).
SAMPLE: dict[str, Any] = {"commits": ["17210ea", "1f4c96f", "91c26e5", "71a02cf", "e9f7503"],
                          "countries": ["US"],
                          "kinds": ["postings_trend", "YoY_postings_trend_ratio",
                                    "aggregate_job_postings"]}
# The backfill: {"start_day": "2020-06-10", "end_day": "2026-08-31"}.


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the selected commits' tracked files and write selection.json. GitHub asks for no
    contact; ``contact_email`` is unused."""
    del contact_email
    countries = set(selection.get("countries", []))
    kinds = set(selection.get("kinds", []))

    def wanted(path: str) -> bool:
        found = TRACKED.fullmatch(path)
        return found is not None and (not countries or found["cc"] in countries) and (
            not kinds or found["file"] in kinds)

    resolved = acquire_history(raw_root, selection, repository=REPOSITORY, branch=BRANCH,
                               cache=CACHE, wanted=wanted)
    resolved.update({key: selection[key] for key in ("countries", "kinds") if key in selection})
    write_selection(raw_root, resolved)
    return resolved
