"""Capture Weekly Petroleum Status Report issues and the release schedule; write selection.json."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from worldreset.adapters._eia.wayback import capture_copy
from worldreset.adapters._eia.wpsr import (
    ARCHIVE_URL,
    SCHEDULE_URL,
    folder_day,
    is_off_schedule,
    issue_folders,
    issue_url,
)
from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.eia_wpsr.adapter import ALL_TABLES, issue_page, table_file
from worldreset.adapters.wayback import first_of_each_content, list_captures

# The sample in samples/eia-wpsr/: tables 1 and 4 of the issues released 2025-12-29 (a Monday,
# 5:00 p.m. on the schedule, for the week ending 12-19) and 2025-12-31 (Wednesday 10:30, week
# ending 12-26, whose prior-week column reprints the first issue's week). The live schedule page
# lists the Monday exception; the 2017-2024 Wayback copies are captured by the backfill.
SAMPLE: dict[str, Any] = {"issues": ["2025_12_29", "2025_12_31"], "tables": ["1", "4"]}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture each issue's tables (and an off-schedule issue's page) and the schedule page, then
    write selection.json.

    ``issues`` names archive folders; or ``start_day`` and ``end_day`` select every issue whose
    folder day falls in that range (read from the archive page, which is not kept). The live
    schedule page is captured as ``schedule/live-<YYYYMMDD>/schedule.php``; with
    ``"wayback": true`` every archived copy of it since 2017 is captured too. A table the archive
    does not have (404) is skipped and becomes the Adapter's Gap. ``contact_email`` is unused.
    """
    del contact_email
    chosen = dict(selection)
    if "issues" not in chosen:
        start, end = date.fromisoformat(chosen.pop("start_day")), date.fromisoformat(chosen.pop("end_day"))
        listing = httpx.get(ARCHIVE_URL, timeout=60.0, follow_redirects=True)
        listing.raise_for_status()
        chosen["issues"] = [folder for folder in issue_folders(listing.text)
                            if start <= folder_day(folder) <= end]
    for folder in chosen["issues"]:
        if is_off_schedule(folder):       # only its page says when it came out
            capture_url(raw_root, issue_page(folder), f"{issue_url(folder)}wpsr_{folder}.php")
        for table in chosen.get("tables", ALL_TABLES):
            try:
                capture_url(raw_root, table_file(folder, table),
                            f"{issue_url(folder)}csv/table{table.lower()}.csv")
            except httpx.HTTPStatusError as error:
                if error.response.status_code != 404:
                    raise
    today = datetime.now(UTC).strftime("%Y%m%d")
    schedules = [f"schedule/live-{today}/schedule.php"]
    capture_url(raw_root, schedules[0], SCHEDULE_URL)
    if chosen.pop("wayback", False):
        # A copy the Archive lists but will not serve stays listed without its file, so the
        # Adapter records a Gap for it: which copies are read decides which listing wins.
        captures = list_captures(SCHEDULE_URL, start="20170101", end=today)
        schedules += [capture_copy(raw_root, SCHEDULE_URL, row.timestamp, "schedule.php")
                      or f"wayback/{row.timestamp}/schedule.php"
                      for row in first_of_each_content(captures)]
    chosen["schedules"] = schedules
    write_selection(raw_root, chosen)
    return chosen
