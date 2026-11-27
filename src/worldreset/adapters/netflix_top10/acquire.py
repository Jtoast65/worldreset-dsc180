"""Capture the Wayback Machine's copies of Netflix's two Top 10 TSVs and write selection.json
(see README.md).

Each file has had two URLs: ``top10.netflix.com/data/`` from the launch (2021-11-16) to
2023-05, and ``www.netflix.com/tudum/top10/data/`` from 2023-06 on (the old URL then answers
301, which is not a copy). The Archive's listings of both URLs are saved and merged by time, and
in each capture window of the selection the first capture of each run of equal content is
captured, as the Archive sent it. A copy that is not the whole table (the crawler cut some
countries copies at 1 MiB) is not saved: the selection lists it under ``incomplete`` with the
reason, and a copy the Archive would not serve under ``unserved``.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Mapping
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import (
    CapturedArtifact,
    load_capture,
    record_capture,
    write_selection,
)
from worldreset.adapters.netflix_top10.adapter import FILENAMES, copy_problem
from worldreset.adapters.wayback import (
    CdxRow,
    capture_copy,
    capture_listing,
    copy_url,
    first_of_each_content,
    read_copy,
    read_listing,
)

# Where each file has been, by the name its listings are saved under.
SITES = {"top10": "https://top10.netflix.com/data/", "tudum": "https://www.netflix.com/tudum/top10/data/"}
# The headers a filtered copy keeps from its whole copy's: the body's encoding and length
# describe the whole copy, not the rows kept.
_WHOLE_BODY_HEADERS = ("content-encoding", "content-length")

# The sample in samples/netflix-top10/: the launch and the weeks after it (launch copies with the
# countries file's old list names, the renamed copy, a copy the crawler cut, Bloodshot's revised
# hours) and the week views begin (a Tuesday in Pacific daylight time), cut to five weeks and,
# in the countries file, to Austria and the United States.
SAMPLE: dict[str, Any] = {
    "series": ["global", "countries"],
    "windows": [["2021-11-16", "2021-12-15"], ["2023-06-15", "2023-06-25"]],
    "filter": {"weeks": ["2021-07-04", "2021-10-31", "2021-11-14", "2021-11-21", "2023-06-18"],
               "countries": ["AT", "US"]},
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save the listings and copies the selection's ``series`` and capture ``windows`` (UTC days,
    ``[first, last]``) need, list them in the selection and write it. With ``filter`` (the
    sample) each whole copy is also saved cut to the filter's weeks and countries, and the
    selection lists those. A rerun reuses every saved file. ``contact_email`` is unused: the
    Archive asks for none."""
    del contact_email
    root = Path(raw_root)
    chosen = dict(selection)
    windows = [(date.fromisoformat(first), date.fromisoformat(last)) for first, last in chosen["windows"]]
    if any(first > last for first, last in windows) or windows != sorted(windows):
        raise ValueError(f"windows must be ordered [first, last] days: {chosen['windows']}")
    start, end = f"{windows[0][0]:%Y%m%d}", f"{windows[-1][1]:%Y%m%d}"
    chosen.update(listings=[], copies={}, incomplete=[], unserved=[])
    for series in chosen["series"]:
        rows: list[CdxRow] = []
        for site, folder in SITES.items():
            name = f"wayback/cdx-{series}-{site}-{start}-{end}.json"
            chosen["listings"].append(capture_listing(root, folder + FILENAMES[series], name,
                                                      start=start, end=end))
            rows += read_listing(root / name)
        rows.sort(key=lambda row: row.timestamp)
        copies: list[str] = []
        for first, last in windows:
            inside = [row for row in rows if f"{first:%Y%m%d}" <= row.timestamp[:8] <= f"{last:%Y%m%d}"]
            for row in first_of_each_content(inside):
                copy, problem = _capture(root, row, series)
                if problem is not None:
                    chosen["incomplete"].append({"copy": copy_url(row.timestamp, row.original),
                                                 "problem": problem})
                elif copy is None:
                    chosen["unserved"].append(copy_url(row.timestamp, row.original))
                else:
                    copies.append(copy.locator if "filter" not in chosen
                                  else _filtered(root, copy, series, chosen["filter"]))
        # A redirect can send two picks the same capture; the locators name the capture served,
        # so sorting them sorts the copies by capture time.
        chosen["copies"][series] = sorted(set(copies))
    write_selection(root, chosen)
    return chosen


def _capture(root: Path, row: CdxRow, series: str) -> tuple[CapturedArtifact | None, str | None]:
    """The copy of ``row`` saved by ``capture_copy``, and why the Archive's copy is not the whole
    table when that is why it was not saved."""
    problems: list[str] = []

    def whole(body: bytes) -> bool:
        problem = copy_problem(body, series)
        if problem is not None:
            problems.append(problem)
        return problem is None

    copy = capture_copy(root, row.original, row.timestamp, FILENAMES[series], digest=row.digest,
                        complete=whole)
    return copy, problems[0] if problems else None


def _filtered(root: Path, copy: CapturedArtifact, series: str, cut: Mapping[str, list[str]]) -> str:
    """Save the whole copy ``copy`` cut to the rows of ``cut``'s weeks (and, in the countries
    file, its countries) as ``filtered/<served>/<name>``, every kept line unchanged, with its
    headers; return its name. Its URL is the copy's plus ``#filtered=<the cut>``."""
    name = copy.locator.replace("wayback/", "filtered/", 1)
    weeks, countries = set(cut["weeks"]), set(cut["countries"])
    lines = read_copy(partial(load_capture, root), copy.locator).split(b"\n")
    header = next(csv.reader([lines[0].decode("utf-8-sig")], delimiter="\t"))
    kept = [lines[0]]
    for line in lines[1:]:
        cells = dict(zip(header, next(csv.reader([line.decode()], delimiter="\t")), strict=True))
        if cells["week"] in weeks and (series == "global" or cells["country_iso2"] in countries):
            kept.append(line)
    marked = f"{copy.url}#filtered=weeks={','.join(sorted(weeks))}"
    if series == "countries":
        marked += f";countries={','.join(sorted(countries))}"
    record_capture(root, name, copy.requested_url, b"\n".join(kept), captured_at=copy.captured_at,
                   content_type=copy.content_type, final_url=marked)
    headers = json.loads(load_capture(root, f"{copy.locator}.headers.json").path.read_text())
    record_capture(root, f"{name}.headers.json", copy.requested_url,
                   json.dumps({key: value for key, value in headers.items() if key not in _WHOLE_BODY_HEADERS},
                              indent=1, sort_keys=True).encode() + b"\n",
                   captured_at=copy.captured_at, content_type="application/json", final_url=marked)
    return name
