"""Capture Short-Term Energy Outlook issue workbooks and the STEO archive table; write selection.json."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.eia_steo.adapter import archive_issues, base_file

OUTLOOK_URL = "https://www.eia.gov/outlooks/steo/outlook.php"
ISSUE_URL = "https://www.eia.gov/outlooks/steo/archives/{name}"
OUTLOOK_FILE = "steo-outlook.html"

# The sample in samples/eia-steo/: the January 2025 issue (1.1 MB; released 2025-01-14, with a
# correction notice of 2025-01-15, so today's file is the repost) and the STEO page (175 KB) for
# the release dates. Only table 2 (energy prices) is read from it.
SAMPLE: dict[str, Any] = {"issues": ["jan25"], "tables": ["2tab"]}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the STEO page and each issue's ``<code>_base.xlsx``, then write selection.json.

    ``issues`` names file codes (``jan25``); or ``start_month`` and ``end_month`` (``YYYY-MM``)
    select every issue the page's archive table lists in that range. ``contact_email`` is unused.
    """
    del contact_email
    chosen = dict(selection)
    outlook = capture_url(raw_root, OUTLOOK_FILE, OUTLOOK_URL)
    if "issues" not in chosen:
        start, end = chosen.pop("start_month"), chosen.pop("end_month")
        listed = archive_issues(outlook.path.read_text(encoding="utf-8", errors="replace"))
        chosen["issues"] = [issue.code for issue in sorted(listed.values(), key=lambda i: i.month)
                            if start <= issue.month <= end]
    for code in chosen["issues"]:
        capture_url(raw_root, base_file(code), ISSUE_URL.format(name=base_file(code)))
    chosen["outlook"] = OUTLOOK_FILE
    write_selection(raw_root, chosen)
    return chosen
