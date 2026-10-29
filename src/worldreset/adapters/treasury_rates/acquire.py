"""Capture Treasury daily par yield curve's Raw captures for a selection and write its selection.json."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, write_selection
from worldreset.adapters.treasury_rates.adapter import selected_days, year_file

URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
       "daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
       "&field_tdr_date_value={year}&page&_format=csv")

# The sample in samples/treasury-rates/: October 2018, read from the 2018 file (17 KB). The 2 Mo
# tenor starts on 2018-10-16, so its empty cells before then give no Record.
SAMPLE: dict[str, Any] = {"start_day": "2018-10-01", "end_day": "2018-10-31"}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the yearly CSV of every year the selection's range touches (one request each),
    then write selection.json. Treasury asks for no contact header; ``contact_email`` is unused."""
    del contact_email
    start, end = selected_days(dict(selection))
    for year in range(start.year, end.year + 1):
        capture_url(raw_root, year_file(year), URL.format(year=year))
    write_selection(raw_root, selection)
    return dict(selection)
