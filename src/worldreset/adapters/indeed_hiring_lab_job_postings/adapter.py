"""Indeed Hiring Lab job postings tracker: every printed value, versioned by commit (README.md).

The tracked files, by path in ``hiring-lab/job_postings_tracker`` (``CC`` a country code):

- ``CC/postings_trend_CC.csv`` and ``CC/new_postings_trend_CC.csv`` (2020-06-10 to 2020-07-21),
  then ``CC/YoY_postings_trend_ratio_CC.csv`` and ``CC/YoY_new_postings_trend_ratio_CC.csv`` (to
  2021-02-04): the old method, measure ``trend``, one national value a day;
- ``CC/aggregate_job_postings_CC.csv`` (from 2021-02-04): the national index, measure ``index``,
  total and new postings in the ``variable`` column;
- ``CC/job_postings_by_sector_CC.csv`` (from 2021-05-27): the index by occupational sector
  (``display_name``), measure ``index``.

The metro, state, regional, city, category and wage-tier files are not read (README.md, Gaps and
limits). Every other rule is the shared walk's (``_indeed_hiring_lab/tracker.py``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import Any

from worldreset.adapters._indeed_hiring_lab.tracker import TrackerAdapter, csv_rows, number

SOURCE_ID = "indeed-hiring-lab-job-postings"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "indeed-hiring-lab-job-postings-v1"
LICENSE_TAG = "indeed-hiring-lab:cc-by-4.0:attribute-indeed-hiring-lab"
REPOSITORY = "https://github.com/hiring-lab/job_postings_tracker"
BRANCH = "master"
TRACKED = re.compile(r"(?P<cc>[A-Z]{2})/(?P<file>postings_trend|new_postings_trend|"
                     r"YoY_postings_trend_ratio|YoY_new_postings_trend_ratio|aggregate_job_postings|"
                     r"job_postings_by_sector)_(?P=cc)\.csv")
# Each column that holds a value, the payload field it fills and what its numbers are.
TREND = "% change in the postings trend since 2020-02-01"
PCT = "% change since 2020-02-01"
INDEX = "index, 2020-02-01 = 100"
VALUE_COLUMNS = {
    "YoY_pct_change_in_postings_trend_from_feb1": ("value", TREND),
    "YoY_pct_change_in_new_postings_trend_from_feb1": ("value", TREND),
    "pct_chng_feb_1": ("value", PCT),
    "seasonally_adjusted_pct_chng_feb_1": ("value", PCT + ", seasonally adjusted"),
    "non_seasonally_adjusted_pct_chng_feb_1": ("value_nsa", PCT + ", not seasonally adjusted"),
    "indeed_job_postings_index": ("value", INDEX),
    "indeed_job_postings_index_SA": ("value", INDEX + ", seasonally adjusted"),
    "indeed_job_postings_index_NSA": ("value_nsa", INDEX + ", not seasonally adjusted"),
}
POSTINGS = {"total postings": "total", "new postings": "new"}
COUNTRIES = {"AU": "Australia", "CA": "Canada", "DE": "Germany", "EA": "euro area", "ES": "Spain",
             "FR": "France", "GB": "United Kingdom", "IE": "Ireland", "IT": "Italy",
             "NL": "Netherlands", "US": "United States"}


def tracked(path: str) -> bool:
    return TRACKED.fullmatch(path) is not None


class IndeedHiringLabJobPostingsAdapter(TrackerAdapter):
    """One Record per changed (country, sector, measure, postings, day) value at each commit."""

    SOURCE_ID = SOURCE_ID
    ADAPTER_VERSION = ADAPTER_VERSION
    LICENSE_TAG = LICENSE_TAG
    COMPARED = ("value", "value_nsa", "unit")

    def read_file(self, path: str, text: str) -> Iterable[tuple[str, dict[str, Any]]]:
        found = TRACKED.fullmatch(path)
        if found is None:
            raise ValueError(f"not a tracked file: {path}")
        country, kind = found["cc"], found["file"]
        header, rows = csv_rows(text)
        values = [name for name in header if name in VALUE_COLUMNS]
        known = {"date", "country", "jobcountry", "variable", "display_name", *VALUE_COLUMNS}
        if not values or set(header) - known:
            raise ValueError(f"unknown header {header}")
        unit = next(VALUE_COLUMNS[name][1] for name in values if VALUE_COLUMNS[name][0] == "value")
        trend = kind.endswith(("trend", "trend_ratio"))
        for row in rows:
            printed_country = row.get("jobcountry") or row.get("country")
            if printed_country != country:
                raise ValueError(f"a row of {path} names country {printed_country!r}")
            day = date.fromisoformat(row["date"]).isoformat()
            if trend:
                postings = "new" if "new_postings" in kind else "total"
            else:
                postings = POSTINGS[row["variable"]]
            sector = row["display_name"] if kind == "job_postings_by_sector" else "all"
            measure = "trend" if trend else "index"
            payload: dict[str, Any] = {
                "country": country, "country_name": COUNTRIES.get(country, country),
                "sector": sector, "measure": measure, "postings": postings, "date": day,
                "value": None, "value_nsa": None, "unit": unit, "column": ",".join(values)}
            for name in values:
                payload[VALUE_COLUMNS[name][0]] = number(row[name])
            yield f"{country}:{sector}:{measure}:{postings}:{day}", payload
