"""Indeed Hiring Lab AI tracker: the AI share of postings, versioned by commit (README.md).

The tracked files of ``hiring-lab/ai-tracker`` (branch ``main``), by name over time: the share
of postings that mention AI in ``AI_posting_<YYYY-MM-DD>_clean.csv`` (2024-04-29 to 2024-09-04),
``ai-postings.csv`` (to 2024-10-15) and ``AI_posting.csv``; the share that mention generative AI
in the ``GenAI`` files of the same names (one of them, 2025-06-18, by occupational category too),
until ``GenAI_posting.csv`` was deleted on 2025-08-15
(its series end there). Dates are printed ``D/M/YY`` up to 2024-09-05 and ISO after. Every other
rule is the shared walk's (``_indeed_hiring_lab/tracker.py``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import Any

from worldreset.adapters._indeed_hiring_lab.tracker import TrackerAdapter, csv_rows, number

SOURCE_ID = "indeed-hiring-lab-ai-tracker"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "indeed-hiring-lab-ai-tracker-v1"
LICENSE_TAG = "indeed-hiring-lab:cc-by-4.0:attribute-indeed-hiring-lab"
REPOSITORY = "https://github.com/hiring-lab/ai-tracker"
BRANCH = "main"
TRACKED = re.compile(r"(?P<measure>AI|GenAI|ai|genai)(?:_posting(?:_\d{4}-\d{2}-\d{2}_clean)?|"
                     r"-postings)\.csv")
MEASURES = {"ai": "AI", "genai": "GenAI"}
LABELS = {"AI": "share of job postings mentioning AI or GenAI",
          "GenAI": "share of job postings mentioning generative AI"}
# The value column's name over time; all hold a percentage of postings.
VALUE_COLUMNS = ("% of job postings", "ma_share_perc", "ai_share", "genai_share",
                 "AI_share_postings", "GenAI_share_postings")
# GenAI_posting.csv of 2025-06-18 (4155b28) split each country by occupational category.
CATEGORY = "normtitlecategory_consistent"
# The 2024-07 files also printed the counts the share is made of; they are not read.
COUNTS = ("AI_count", "GenAI_count", "total")
COUNTRIES = {"AU": "Australia", "CA": "Canada", "DE": "Germany", "ES": "Spain", "FR": "France",
             "GB": "United Kingdom", "IE": "Ireland", "IT": "Italy", "JP": "Japan",
             "NL": "Netherlands", "US": "United States"}


def tracked(path: str) -> bool:
    return TRACKED.fullmatch(path) is not None


def day(text: str) -> str:
    """"2024-09-30" as printed, or "31/8/24" (day/month/year, the 2024 files) as 2024-08-31."""
    if "/" in text:
        dd, mm, yy = (int(part) for part in text.split("/"))
        return date(2000 + yy, mm, dd).isoformat()
    return date.fromisoformat(text).isoformat()


class IndeedHiringLabAiTrackerAdapter(TrackerAdapter):
    """One Record per changed (country, measure, day) share at each commit."""

    SOURCE_ID = SOURCE_ID
    ADAPTER_VERSION = ADAPTER_VERSION
    LICENSE_TAG = LICENSE_TAG
    COMPARED = ("value",)

    def read_file(self, path: str, text: str) -> Iterable[tuple[str, dict[str, Any]]]:
        found = TRACKED.fullmatch(path)
        if found is None:
            raise ValueError(f"not a tracked file: {path}")
        measure = MEASURES[found["measure"].lower()]
        header, rows = csv_rows(text)
        values = [name for name in header if name in VALUE_COLUMNS]
        dates = [name for name in header if name in ("date", "modified_date")]
        if len(values) != 1 or len(dates) != 1 or not set(header) <= {
                *values, *dates, "jobcountry", CATEGORY, *COUNTS}:
            raise ValueError(f"unknown header {header}")
        for row in rows:
            country, when = row["jobcountry"], day(row[dates[0]])
            category = row.get(CATEGORY) or "all"
            yield f"{country}:{measure}:{category}:{when}", {
                "country": country, "country_name": COUNTRIES.get(country, country),
                "measure": measure, "measure_label": LABELS[measure], "category": category,
                "date": when, "value": number(row[values[0]]), "unit": "% of job postings",
                "column": values[0]}
