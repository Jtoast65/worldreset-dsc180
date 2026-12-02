"""Capture BLS release pages: the archive listing, each selected release's archive page and,
where that page is not the first print, a release-day Wayback copy of the current page.

bls.gov refuses requests without a contact in the User-Agent, so every request carries the one
passed as ``--contact-email`` (never stored in code or samples). The Wayback Machine is asked
only through ``wayback.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from worldreset.adapters._bls_news_release.release import (
    BASE_URL,
    ZONE,
    Page,
    archive_url,
    current_url,
    decode,
    listed_releases,
)
from worldreset.adapters.capture import capture_url, contact_headers, load_capture
from worldreset.adapters.wayback import capture_copy, capture_listing, read_copy, read_listing


def release_day_copy(raw_root: Path, stem: str, page: Page) -> str | None:
    """The first Wayback copy of ``<stem>.nr0.htm`` taken on the release day (Eastern) after the
    release time that prints this release's day, as a Raw capture filename; None when there is
    none."""
    day = page.release_day
    url = current_url(stem)
    listing = capture_listing(raw_root, url, f"wayback-listings/{stem}.nr0-{day:%Y%m%d}.txt",
                              start=f"{day:%Y%m%d}", end=f"{day + timedelta(1):%Y%m%d}")
    for row in read_listing(Path(raw_root) / listing):
        local = row.time.astimezone(ZoneInfo(ZONE))
        if row.statuscode != "200" or local.date() != day or row.time < page.release_time:
            continue
        copy = capture_copy(raw_root, url, row.timestamp, f"{stem}.nr0.htm", digest=row.digest,
                            complete=lambda body: b"</html>" in body.lower())
        if copy is None:
            continue
        body = read_copy(partial(load_capture, raw_root), copy.locator)
        if Page.read(decode(body)).release_day == day:
            return copy.locator
    return None


def acquire_releases(raw_root: Path, selection: Mapping[str, Any], *, stem: str, program: str,
                     contact_email: str | None,
                     extra: Any = None) -> dict[str, Any]:
    """The selection for ``stem``'s releases between ``start_day`` and ``end_day`` (only those
    of ``days`` when it is given). ``program`` names the listing page
    (``/bls/news-release/<program>.htm``). ``extra(raw_root, page, entry, headers)`` adds a
    Source's own files to a release's entry. ``release_day_copies: false`` skips the Wayback
    copies (for a machine the Archive refuses); the Adapter then Gaps those first prints."""
    raw_root = Path(raw_root)
    headers = contact_headers(contact_email)
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    only = set(selection.get("days", []))
    stamp = datetime.now(ZoneInfo("UTC")).strftime("%Y%m%d")
    listing = capture_url(raw_root, f"listing/{program}-{stamp}.htm",
                          f"{BASE_URL}/bls/news-release/{program}.htm", headers=headers)
    days = [day for day in listed_releases(decode(listing.path.read_bytes()), stem)
            if start <= day <= end and (not only or day.isoformat() in only)]
    if only and len(days) != len(only):
        raise ValueError(f"the listing has no release on {sorted(only - {d.isoformat() for d in days})}")
    releases = []
    for day in days:
        name = f"archives/{stem}_{day:%m%d%Y}.htm"
        archive = capture_url(raw_root, name, archive_url(stem, day), headers=headers, timeout=120.0)
        page = Page.read(decode(archive.path.read_bytes()))
        entry: dict[str, Any] = {"release_day": day.isoformat(), "archive": name, "copy": None}
        first = page.reissued_on is None and page.last_modified == day
        if not first and selection.get("release_day_copies", True):
            entry["copy"] = release_day_copy(raw_root, stem, page)
        if extra is not None:
            extra(raw_root, page, entry, headers)
        releases.append(entry)
    return {**dict(selection), "listing": listing.locator, "releases": releases}
