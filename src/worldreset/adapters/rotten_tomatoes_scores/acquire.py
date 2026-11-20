"""Capture the Wayback Machine's copies of Rotten Tomatoes film pages and write selection.json
(see README.md).

For each film the selection names by its page URL, the Archive's listing of that URL from
``FIRST_DAY`` to ``LAST_DAY`` is saved, and inside each of the film's day windows the last
successful capture of each UTC day that the Archive serves with its listed bytes is captured, as
the Archive sent it. A film whose URL the
Archive lists no successful capture of is an error: the URL is wrong (slugs vary, e.g.
``oppenheimer_2023``, ``tenet``), and an empty Source would hide that.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import (
    CapturedArtifact,
    load_capture,
    record_capture,
    write_selection,
)
from worldreset.adapters.rotten_tomatoes_scores.adapter import FIRST_DAY, LAST_DAY, parse_films
from worldreset.adapters.rotten_tomatoes_scores.film_page import film_parts, read_page
from worldreset.adapters.wayback import (
    CdxRow,
    capture_copy,
    capture_listing,
    copy_url,
    read_copy,
    read_listing,
)

# The headers a cut copy keeps from its whole copy's: the body's encoding and length describe the
# whole copy, not the cut.
_WHOLE_BODY_HEADERS = ("content-encoding", "content-length")

# The sample in samples/rotten-tomatoes-scores/, film pages in each score block layout: The
# Mummy (2017) the day after its release, not Certified Fresh; Dunkirk in the panel's late-2018
# arrangement and on 2024-05-01, whose JSON-LD rates the audience score, not the Tomatometer;
# Tenet on its second US weekend, with a verified audience score; Oppenheimer from the day before
# its release to the first days of its audience score, then on 2024-06-03, whose page also lists
# other films' scores (the franchise list and the scorecard element's opening line, kept in the
# cut: the PR's reader took The Batman's 87 from them), and 2025-11-07, sent gzip-encoded. Each
# copy is saved cut to the parts about the film (``_cut``).
SAMPLE: dict[str, Any] = {
    "films": [
        {"url": "https://www.rottentomatoes.com/m/the_mummy_2017", "days": [["2017-06-10", "2017-06-10"]]},
        {"url": "https://www.rottentomatoes.com/m/dunkirk_2017",
         "days": [["2018-11-04", "2018-11-04"], ["2024-05-01", "2024-05-01"]]},
        {"url": "https://www.rottentomatoes.com/m/tenet", "days": [["2020-09-15", "2020-09-15"]]},
        {"url": "https://www.rottentomatoes.com/m/oppenheimer_2023",
         "days": [["2023-07-20", "2023-07-23"], ["2024-06-03", "2024-06-03"], ["2025-11-07", "2025-11-07"]]},
    ],
    "cut": ["root.RottenTomatoes.context.franchiseVeneerMoviesAndTvList = ", "<media-scorecard"],
}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Save each film's listing and the last successful capture of each day in its ``days``
    windows that the Archive serves as listed, list them in the selection (``listing``,
    ``copies``, and ``unserved`` for the captures of a day the Archive would serve none of as
    listed), and write it. With ``cut`` (the sample: a list of line
    starts to keep besides the film's parts) each copy is also saved cut (``_cut``), and the
    selection lists the cut copies. A rerun reuses every saved file. ``contact_email`` is unused:
    the Archive asks for none."""
    del contact_email
    root = Path(raw_root)
    chosen = dict(selection)
    films = []
    for film, entry in zip(parse_films(chosen), chosen["films"], strict=True):
        listing = capture_listing(root, film.url, f"wayback/cdx-{film.slug}-{FIRST_DAY:%Y%m%d}-{LAST_DAY:%Y%m%d}.json",
                                  start=f"{FIRST_DAY:%Y%m%d}", end=f"{LAST_DAY:%Y%m%d}")
        rows = read_listing(root / listing)
        if not any(row.statuscode == "200" for row in rows):
            raise ValueError(f"the Archive lists no successful capture of {film.url} from {FIRST_DAY} "
                             f"to {LAST_DAY}: check the film's page URL")
        # The successful captures of each day in the film's windows, the latest first: the last
        # is the page nearest the day's end. When the Archive will not serve a capture with its
        # listed bytes, the day's earlier ones are tried in turn: it answers some requests with a
        # redirect to another capture (Wonder Woman 1984's 2021-01-13 21:56 to that day's 19:50),
        # and some stored digests never match the bytes it replays (Avengers: Endgame's only
        # capture of 2019-06-24, an ArchiveBot crawl of a chunked body).
        days: dict[str, list[CdxRow]] = {}
        for row in rows:
            if row.statuscode == "200" and film.covers(row.time.date()):
                days.setdefault(row.timestamp[:8], []).insert(0, row)
        copies: list[str] = []
        unserved: list[str] = []
        for tries in days.values():
            for row in tries:
                # By the row's own URL: the listing holds the page's http, bare-domain and
                # trailing-slash variants too, each a capture of the same page.
                copy = capture_copy(root, row.original, row.timestamp, f"{film.slug}.html", digest=row.digest)
                if copy is not None:
                    copies.append(copy.locator if "cut" not in chosen else _cut(root, copy, film.path, chosen["cut"]))
                    break
            else:
                unserved.extend(copy_url(row.timestamp, row.original) for row in tries)
        # A redirect can send two picks the same capture; the locators name the capture served,
        # so sorting them sorts the copies by capture time.
        films.append({**entry, "listing": listing, "copies": sorted(set(copies)), "unserved": unserved})
    chosen["films"] = films
    write_selection(root, chosen)
    return chosen


def _cut(root: Path, copy: CapturedArtifact, path: str, keep_lines: Sequence[str]) -> str:
    """Save the whole copy ``copy`` cut to the parts of the page about the film (``film_parts``)
    and the lines that start with one of ``keep_lines``, as ``cut/<served>/<name>``; return its
    name. The page's other parts name critics and users (reviews, quotes, comments), which a
    sample must not hold.

    Every kept part is unchanged but the JSON-LD's ``review`` list, cut out: it names critics.
    The cut's URL is the copy's plus ``#cut=film-parts`` (and the kept line starts), its headers
    the copy's less its encoding and length. It reads as the whole copy does: checked here."""
    name = copy.locator.replace("wayback/", "cut/", 1)
    page = read_copy(partial(load_capture, root), copy.locator)
    text = page.decode("utf-8")
    parts = film_parts(text)
    lines = [line for line in text.splitlines() if line.lstrip().startswith(tuple(keep_lines))]
    body = "\n".join([parts.canonical, _without_reviews(parts.json_ld), *parts.block, *lines]).encode()
    if read_page(body, path) != read_page(page, path):
        raise ValueError(f"the cut of {copy.locator} does not read as the copy")
    kept = [start for start in keep_lines if any(line.lstrip().startswith(start) for line in lines)]
    marked = f"{copy.url}#cut=film-parts" + "".join(f";line={start.strip()}" for start in kept)
    record_capture(root, name, copy.requested_url, body, captured_at=copy.captured_at,
                   content_type=copy.content_type, final_url=marked)
    headers = json.loads(load_capture(root, f"{copy.locator}.headers.json").path.read_text())
    record_capture(root, f"{name}.headers.json", copy.requested_url,
                   json.dumps({key: value for key, value in headers.items() if key not in _WHOLE_BODY_HEADERS},
                              indent=1, sort_keys=True).encode() + b"\n",
                   captured_at=copy.captured_at, content_type="application/json", final_url=marked)
    return name


def _without_reviews(script: str) -> str:
    """The JSON-LD script element ``script`` without its Movie's ``review`` list and the comma
    before it, every other byte unchanged."""
    movie = json.loads(re.fullmatch(r"<script[^>]*>(.*)</script>", script, re.DOTALL)[1])
    if "review" not in movie:
        return script
    found = re.search(r',\s*"review"\s*:\s*(?=\[)', script)
    if found is None:
        raise ValueError("the JSON-LD review list does not follow another member")
    cut = script[:found.start()] + script[json.JSONDecoder().raw_decode(script, found.end())[1]:]
    if json.loads(re.fullmatch(r"<script[^>]*>(.*)</script>", cut, re.DOTALL)[1]) != \
            {key: value for key, value in movie.items() if key != "review"}:
        raise ValueError("the JSON-LD review list did not cut out cleanly")
    return cut
