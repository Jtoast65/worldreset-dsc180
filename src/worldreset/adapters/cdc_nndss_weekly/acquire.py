"""Two data routes, paged Stacks discovery, and immutable publication evidence."""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

from worldreset.adapters.capture import write_selection

from .evidence import stacks_info, stacks_listing
from .io import Fetcher
from .parser import crosswalk
from .selection import (
    LONG,
    PAGE_SIZE,
    data_url,
    listing_url,
    metadata_url,
    mmwr_url,
    selected_weeks,
    tables,
    validate,
    wanted_periods,
)

SAMPLE = {
    "start": "2017-01-01",
    "end": "2026-08-31",
    "tables": [
        {"id": "hatw-7gqy", "year": 2017, "weeks": [2], "areas": ["UNITED STATES"]},
        {"id": "5fyu-rtk3", "year": 2018, "weeks": [1], "diseases": ["Anthrax"]},
        {"id": "9qys-crt2", "year": 2018, "weeks": [1], "areas": ["UNITED STATES"]},
        {"id": "hjax-h34q", "year": 2019, "weeks": [1], "areas": ["US RESIDENTS"]},
        {"id": "7xhe-mv2e", "year": 2020, "weeks": [1], "areas": ["US RESIDENTS"]},
        {"id": "9k8a-cbgx", "year": 2021, "weeks": [2], "areas": ["US RESIDENTS"]},
        {"id": "kpbd-vsd5", "year": 2022, "weeks": [2], "areas": ["US RESIDENTS"]},
        {
            "id": LONG,
            "year": 2022,
            "weeks": [2],
            "areas": ["US RESIDENTS"],
            "diseases": ["Malaria"],
        },
        {
            "id": LONG,
            "year": 2024,
            "weeks": [49],
            "areas": ["US RESIDENTS"],
            "diseases": ["Pertussis"],
        },
        {
            "id": LONG,
            "year": 2025,
            "weeks": [1],
            "areas": ["U.S. Residents"],
            "diseases": ["Measles, Indigenous"],
        },
    ],
    "releases": [
        "https://stacks.cdc.gov/view/cdc/50792",
        "https://stacks.cdc.gov/view/cdc/50805",
        "https://stacks.cdc.gov/view/cdc/61923",
        "https://stacks.cdc.gov/view/cdc/84152",
        "https://stacks.cdc.gov/view/cdc/100778",
        "https://stacks.cdc.gov/view/cdc/113837",
        "https://stacks.cdc.gov/view/cdc/174748",
        "https://stacks.cdc.gov/view/cdc/175536",
    ],
}


def acquire(raw_root: Path, selection: dict, *, contact_email=None, client=None, sleep=time.sleep):
    validate(selection)
    root = Path(raw_root)
    write_selection(root, selection, keep_existing=True)
    if client is None:
        agent = "WorldReset-research/0.1" + (f" ({contact_email})" if contact_email else "")
        with httpx.Client(timeout=60, headers={"User-Agent": agent}) as session:
            return acquire(root, selection, client=session, sleep=sleep)
    fetcher = Fetcher(root, client, sleep)
    failures = []
    try:
        for table in tables(selection, fetcher.fetch):
            try:
                meta = fetcher.fetch(metadata_url(table["id"]), projection="schema")
                mapping = crosswalk(json.loads(meta.path.read_bytes())["data"], table["year"])
                weeks = selected_weeks(selection, table)
                if not weeks:
                    continue
                for offset in range(0, 100000000, PAGE_SIZE):
                    artifact = fetcher.fetch(data_url(table, mapping, weeks, offset))
                    rows = json.loads(artifact.path.read_bytes())
                    if not isinstance(rows, list):
                        raise TypeError("invalid_rows")
                    if len(rows) < PAGE_SIZE:
                        break
            except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError):
                failures.append(
                    {
                        "dataset": table["id"],
                        "year": table["year"],
                        "reason": "data_acquisition_failed",
                    }
                )
    except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError):
        failures.append({"reason": "catalog_acquisition_failed"})
    releases = set(selection.get("releases", []))
    for year, week in wanted_periods(selection):
        if year == 2017:
            try:
                fetcher.fetch(mmwr_url(week), "html")
            except (OSError, ValueError, httpx.HTTPError):
                failures.append({"year": year, "week": week, "reason": "mmwr_acquisition_failed"})
        elif "releases" not in selection:
            url = listing_url(year, week)
            seen = set()
            try:
                while url:
                    if url in seen:
                        raise ValueError("pagination_loop")
                    seen.add(url)
                    artifact = fetcher.fetch(url, "html")
                    entries, url = stacks_listing(artifact.path.read_bytes(), url)
                    releases.update(
                        u for u, e in entries.items() if (e["year"], e["week"]) == (year, week)
                    )
            except (OSError, ValueError, httpx.HTTPError):
                failures.append({"year": year, "week": week, "reason": "stacks_discovery_failed"})
    for url in sorted(releases):
        try:
            artifact = fetcher.fetch(url, "html")
            _, _, _, _, pdf_url = stacks_info(artifact.path.read_bytes(), url)
            fetcher.fetch(pdf_url, "pdf")
        except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError):
            failures.append({"url": url, "reason": "release_acquisition_failed"})
    (root / "acquisition-report.json").write_text(json.dumps({"failures": failures}, indent=2))
    return dict(selection)
