"""Capture the Philadelphia Fed SPF's Raw captures for a selection and write its selection.json.

Live files: the release-date list, the errata list, the two median workbooks, the two
decline-probability files and the mean probability file of each name in ``probabilities``.
Release PDFs: each survey's first print, chosen on evidence (``choose_print``). The live PDF is
the first print when it says it was last saved by the end of the release day (New York). When it
was saved later (the PDFs of 2017Q1-2022Q2 were re-saved in May 2022, 2024Q1's on 2024-02-12),
the first print is the Archive's first whole copy captured before that save, found through
``worldreset.adapters.wayback``:

- the Archive holds the PDFs under two folders (``research-and-data/real-time-center/...`` until
  the site moved in late 2020, ``frbp/assets/...`` after), some as ``spfq117.pdf?la=en`` and some
  on the host without ``www``: the year folder of both bases is listed by prefix and the rows of
  one file merged by time, each fetched by its own ``original``;
- its crawler cut some copies at 1 MiB (the first captures of spfq319 and spfq420), and the CDX
  digest is of the cut bytes, so a copy counts only if it ends with the PDF trailer and its last
  page parses; the next capture of a new content is then tried.

Earlier captures that are all cut or refused give no PDF (the Adapter's Gap), never a later copy.
A live PDF saved after its release with no capture before that save anywhere (2026Q3) is kept:
nothing can show an earlier print. ``selection.json`` gets ``pdfs`` (each survey's PDF among the
Raw captures) and ``listings`` (the listings read, by year), which the Adapter checks again. The
Philadelphia Fed asks for no contact address, so requests carry the repository's default
User-Agent.

    uv run python scripts/acquire-samples.py --source spf --raw-root samples
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact, capture_url, load_capture, write_selection
from worldreset.adapters.spf.adapter import (
    ERRATA_FILE,
    GROWTH_BOOK,
    LEVEL_BOOK,
    RECESS_MEAN,
    RECESS_MEDIAN,
    RELEASE_DATES,
    ZONE,
    file_rows,
    pdf_digest,
    probability_file,
    proven_print,
    release_dates,
    selected_surveys,
)
from worldreset.adapters.spf.release_pdf import PdfDates, pdf_dates
from worldreset.adapters.wayback import (
    CdxRow,
    capture_copy,
    capture_listing,
    first_of_each_content,
    origin_last_modified,
    read_copy,
    read_listing,
)
from worldreset.core.time_rules import end_of_day

BASE = ("https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/"
        "survey-of-professional-forecasters")
OLD_BASE = ("https://www.philadelphiafed.org/-/media/research-and-data/real-time-center/"
            "survey-of-professional-forecasters")
LIVE = {
    RELEASE_DATES: f"{BASE}/spf-release-dates.txt",
    ERRATA_FILE: f"{BASE}/{ERRATA_FILE}",
    LEVEL_BOOK: f"{BASE}/historical-data/medianlevel.xlsx",
    GROWTH_BOOK: f"{BASE}/historical-data/mediangrowth.xlsx",
    RECESS_MEDIAN: f"{BASE}/data-files/files/{RECESS_MEDIAN}",
    RECESS_MEAN: f"{BASE}/data-files/files/{RECESS_MEAN}",
}

# The sample in samples/spf/: survey 2025Q1, whose real GDP median and probability bins for 2028
# an erratum of 2025-05-16 changed, with the real GDP probability file.
SAMPLE: dict[str, Any] = {"first_survey": "2025Q1", "last_survey": "2025Q1",
                          "probabilities": ["PRGDP"]}


def acquire(raw_root: Path, selection: dict[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the live files and each selected survey's first-print PDF, then write
    selection.json with ``pdfs`` and ``listings``. ``contact_email`` is unused (see the module
    docstring)."""
    raw_root = Path(raw_root)
    names = {**LIVE, **{probability_file(name): f"{BASE}/data-files/files/{probability_file(name)}"
                        for name in selection.get("probabilities", [])}}
    for filename, url in names.items():
        magic = b"" if filename == RELEASE_DATES else b"%PDF" if filename.endswith(".pdf") else b"PK"
        _capture(raw_root, filename, url, magic)
    released = release_dates((raw_root / RELEASE_DATES).read_bytes().decode("latin-1"))
    today = f"{datetime.now(UTC):%Y%m%d}"
    listings: dict[str, list[str]] = {}

    def year_rows(year: int) -> list[CdxRow]:
        if str(year) not in listings:
            listings[str(year)] = _listings(raw_root, year, today)
        return [row for name in listings[str(year)] for row in read_listing(raw_root / name)]

    pdfs: dict[str, str] = {}
    for survey in selected_surveys(selection):
        if survey not in released:
            continue                            # the Adapter's Gap release_date_unknown
        name = f"spfq{survey.quarter}{survey.year % 100:02d}.pdf"
        live = _capture(raw_root, f"pdf/{name}", f"{BASE}/{survey.year}/{name}", b"%PDF")
        chosen = choose_print(
            live, end_of_day(released[survey], ZONE),
            lambda survey=survey: file_rows(year_rows(survey.year), survey),
            lambda row, name=name: capture_copy(raw_root, row.original, row.timestamp, name,
                                                digest=row.digest, complete=whole_pdf),
            partial(capture_dates, raw_root),
            lambda capture: pdf_digest(capture.path.read_bytes()))
        if chosen is not None:
            pdfs[survey.code] = chosen.locator
    chosen_selection = {key: value for key, value in selection.items()
                        if key not in ("pdfs", "listings")}
    chosen_selection |= {"pdfs": pdfs, "listings": listings}
    write_selection(raw_root, chosen_selection)
    return chosen_selection


def choose_print(live: CapturedArtifact, release_end: datetime,
                 rows: Callable[[], list[CdxRow]],
                 fetch: Callable[[CdxRow], CapturedArtifact | None],
                 dates: Callable[[CapturedArtifact], PdfDates],
                 digest: Callable[[CapturedArtifact], str]) -> CapturedArtifact | None:
    """The survey's first print on evidence (``proven_print``): the live PDF when it says it was
    saved by the end of the release day, or when the Archive holds it and no other content before
    its save; else the first whole Archive copy captured before that save (any, for an undated
    live PDF), if it proves the release itself. None otherwise: never a later copy in place of an
    earlier print. ``rows`` lists the PDF's captures in listings that run from the start of the
    release's year to today (read only when needed), ``fetch`` captures one, ``dates`` dates one
    and ``digest`` gives its Archive digest."""
    live_saved = dates(live).saved
    if live_saved is not None and live_saved <= release_end:
        return live
    captures = rows()
    if proven_print(dates(live), release_end, digest(live), captures):
        return live
    earlier = [row for row in captures if row.statuscode == "200"
               and (live_saved is None or row.time < live_saved)]
    for row in first_of_each_content(earlier):
        copy = fetch(row)
        if copy is not None:
            return copy if proven_print(dates(copy), release_end, digest(copy), captures) else None
    return None


def capture_dates(raw_root: Path, capture: CapturedArtifact) -> PdfDates:
    """A captured release PDF's dates, as the Adapter reads them: its own, and for an Archive copy
    the origin's Last-Modified too."""
    load = partial(load_capture, raw_root)
    if not capture.locator.startswith("wayback/"):
        return pdf_dates(capture.path.read_bytes())
    return pdf_dates(read_copy(load, capture.locator))._replace(
        origin=origin_last_modified(load, capture.locator))


def _listings(raw_root: Path, year: int, today: str) -> list[str]:
    """Save the listing of the year's release PDFs under both folders; their filenames."""
    return [capture_listing(raw_root, f"{base}/{year}/spfq",
                            f"wayback/cdx-{label}-{year}-spfq-to-{today}.json",
                            start=f"{year}0101", end=today, prefix=True)
            for label, base in (("research-and-data", OLD_BASE), ("frbp-assets", BASE))]


def whole_pdf(body: bytes) -> bool:
    """A copy ends with the PDF trailer and its last page parses (a cut copy does neither)."""
    import pypdf
    from pypdf.errors import PyPdfError

    if not body.rstrip().endswith(b"%%EOF"):
        return False
    try:
        pypdf.PdfReader(io.BytesIO(body)).pages[-1].extract_text()
    except PyPdfError:
        return False
    return True


def _capture(raw_root: Path, filename: str, url: str, magic: bytes) -> CapturedArtifact:
    """``capture_url``, refusing a body that is not the file asked for: the site answers some
    wrong URLs with its HTML page and status 200."""
    capture = capture_url(raw_root, filename, url, timeout=120.0)
    if not capture.path.read_bytes().startswith(magic):
        raise ValueError(f"{url} sent no file ({capture.content_type}); see {capture.path}")
    return capture
