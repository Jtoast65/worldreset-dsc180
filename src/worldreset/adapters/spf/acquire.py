"""Capture the Philadelphia Fed SPF's Raw captures for a selection and write its selection.json.

Live files: the release-date list, the median workbooks and the mean probability files. Release
PDFs: each survey's first print. The PDFs of 2017Q1-2022Q2 were re-saved in May 2022, so for those
surveys the first Wayback copy is the first print; later surveys are read live.

Wayback copies are fetched here rather than with ``capture_url``, which decodes gzip and drops
the response headers: the request asks for ``Accept-Encoding: identity``, the body is saved as
sent (``iter_raw``), and a copy is accepted only if the PDF parses to its last page (a copy can be
cut at exactly 1 MiB and still match its CDX digest). The response headers are saved beside the
copy as ``<name>.headers.json``.

web.archive.org refuses connections from some cloud hosts; run this where it answers:

    uv run python scripts/acquire-samples.py --source spf --raw-root samples --contact-email you@ucsd.edu
"""

from __future__ import annotations

import io
import json
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from worldreset.adapters.capture import (
    capture_url,
    contact_headers,
    record_capture,
    write_selection,
)
from worldreset.adapters.spf.adapter import (
    GROWTH_BOOK,
    LEVEL_BOOK,
    RELEASE_DATES,
    Survey,
    selected_surveys,
)

BASE = "https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/survey-of-professional-forecasters"
OLD_BASE = ("https://www.philadelphiafed.org/-/media/research-and-data/real-time-center/"
            "survey-of-professional-forecasters")
LIVE = {
    RELEASE_DATES: f"{BASE}/spf-release-dates.txt",
    LEVEL_BOOK: f"{BASE}/historical-data/medianlevel.xlsx",
    GROWTH_BOOK: f"{BASE}/historical-data/mediangrowth.xlsx",
}
PROBABILITY_URL = BASE + "/historical-data/mean_{name}_level.xlsx"
CDX = "https://web.archive.org/cdx/search/cdx"
# The first copies of these two are cut at 1 MiB; Xinyue checked the next ones.
WAYBACK_OVERRIDES = {"2019Q3": "20201027113306", "2020Q4": "20210315211156"}
RESAVED_THROUGH = Survey(2022, 2)
PAUSE_SECONDS = 5.0

# The sample in samples/spf/: survey 2025Q1, whose real GDP level an erratum of 2025-05-16
# changed, with the real GDP probability file.
# The probability file's URL below answers with an HTML page, so it is left out until fixed.
SAMPLE: dict[str, Any] = {"first_survey": "2025Q1", "last_survey": "2025Q1"}


def pdf_url(survey: Survey) -> str:
    name = f"spfq{survey.quarter}{survey.year % 100:02d}.pdf"
    base = OLD_BASE if survey.year <= 2020 else BASE
    return f"{base}/{survey.year}/{name}"


def parses_to_end(body: bytes) -> bool:
    import pypdf
    from pypdf.errors import PyPdfError

    try:
        reader = pypdf.PdfReader(io.BytesIO(body), strict=False)
        reader.pages[len(reader.pages) - 1].extract_text()
    except (PyPdfError, ValueError, KeyError, IndexError, OSError):     # a cut copy
        return False
    return len(reader.pages) > 0


def wayback_timestamps(client: httpx.Client, url: str) -> list[str]:
    response = client.get(CDX, params={"url": url, "output": "json", "fl": "timestamp,statuscode",
                                       "filter": "statuscode:200"})
    response.raise_for_status()
    rows = response.json()
    return [row[0] for row in rows[1:]]


def capture_wayback_pdf(raw_root: Path, client: httpx.Client, survey: Survey) -> None:
    """Save the earliest complete Wayback copy of the survey's PDF and its response headers."""
    name = survey.pdf_name()
    if (Path(raw_root) / name).exists():
        return
    url = pdf_url(survey)
    stamps = wayback_timestamps(client, url)
    if survey.code in WAYBACK_OVERRIDES:
        stamps = [WAYBACK_OVERRIDES[survey.code]]
    for stamp in stamps:
        time.sleep(PAUSE_SECONDS)
        copy = f"https://web.archive.org/web/{stamp}id_/{url}"
        with client.stream("GET", copy, headers={"Accept-Encoding": "identity"}) as response:
            if response.status_code != 200:
                continue
            body = b"".join(response.iter_raw())
            headers = dict(response.headers)
        if not parses_to_end(body):
            continue
        captured = datetime.now(UTC)
        record_capture(raw_root, name, copy, body, captured_at=captured,
                       content_type=headers.get("content-type"))
        record_capture(raw_root, name + ".headers.json", copy,
                       json.dumps(headers, indent=2, sort_keys=True).encode(),
                       captured_at=captured, content_type="application/json")
        return
    raise RuntimeError(f"no complete Wayback copy of {url}")


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Capture the live files, each selected probability file and each survey's first-print PDF,
    then write selection.json."""
    headers = contact_headers(contact_email)
    for filename, url in LIVE.items():
        capture_url(raw_root, filename, url, headers=headers)
    for name in selection.get("probabilities", []):
        capture_url(raw_root, f"Mean_{name}_Level.xlsx", PROBABILITY_URL.format(name=name.lower()),
                    headers=headers)
    with httpx.Client(timeout=120, follow_redirects=True, headers=headers) as client:
        for survey in selected_surveys(selection):
            if survey.index <= RESAVED_THROUGH.index:
                capture_wayback_pdf(raw_root, client, survey)
            else:
                capture_url(raw_root, survey.pdf_name(), pdf_url(survey), headers=headers)
    write_selection(raw_root, selection)
    return dict(selection)
