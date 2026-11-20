"""Read a film's scores from one Rotten Tomatoes film page, only from the parts about the film.

A film page carries other films' scores too (recommendation carousels, franchise lists, the
header's "Certified Fresh Picks"; on Oppenheimer's page of 2024-06-03 the first
``"audienceScore":87`` is The Batman's), so nothing here searches the whole page for a score or a
word. The page is first cut to the parts about the film (``film_parts``), and only those are read:

- its canonical link, which names the page (it must be the page asked for);
- its JSON-LD ``Movie`` object: the film's name, and an ``aggregateRating`` that must agree with
  the score block (it rates the Tomatometer on most pages, the audience score on some);
- the film's score block, in one of four layouts (README.md, "Page layouts"), with the score
  data the page carries for it: the Tomatometer, its review count and the Certified Fresh flag;
  the audience score, its kind (verified ticket buyers or all users), the number of ratings it
  is computed from, and its own certified badge where the layout has one.

A page without these parts, with score blocks of several layouts, or whose parts do not read as
their layout does or contradict each other, is unreadable: ``UnreadablePage``, which the Adapter
records as a Gap (fail closed). A copy that holds only part of the score block the page showed is
``AudienceNotInCopy``, also a Gap. JSON shapes no real page has shown (a JSON object that is null
or a list, a score row of three halves) are not caught: they stop the run as errors.
"""

from __future__ import annotations

import html as html_text
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

_CANONICAL = re.compile(r'<link\b[^>]*\brel="canonical"[^>]*>')
_JSON_LD = re.compile(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', re.DOTALL)


class UnreadablePage(ValueError):
    """A capture this module cannot read as a film page with scores: a Gap, never a Record."""


class AudienceNotInCopy(UnreadablePage):
    """A copy whose score row holds the Tomatometer half only (captures of 2019-05 and 2019-06):
    the page drew the audience half in the browser, so the copy cannot tell whether the film had
    an audience score then, or what it was. A Gap, never a version whose audience score is null:
    that would hide the score the previous version shows and state a change no page made."""


@dataclass(frozen=True)
class FilmScores:
    """What one capture of a film page shows. A value the capture does not show is None."""

    title: str
    tomatometer: int | None
    review_count: int | None
    certified: bool | None              # Certified Fresh; None without a Tomatometer
    audience_score: int | None
    audience_count: int | None          # the ratings the audience score is computed from
    audience_verified: bool | None      # the score is of verified ticket buyers, not all users
    audience_certified: bool | None     # the audience score's own badge, where the layout has one

    def state(self) -> tuple[Any, ...]:
        """Every value but the title: a capture with another state is a new version. A title
        changes with page redesigns ("Oppenheimer", then "Oppenheimer (2023)"), not with scores."""
        return (self.tomatometer, self.review_count, self.certified, self.audience_score,
                self.audience_count, self.audience_verified, self.audience_certified)


@dataclass(frozen=True)
class _Block:
    """What a score block shows."""

    tomatometer: int | None
    review_count: int | None
    certified: bool | None
    audience_score: int | None = None
    audience_count: int | None = None
    audience_verified: bool | None = None
    audience_certified: bool | None = None


@dataclass(frozen=True)
class FilmParts:
    """The parts of a page about the film, each as the page has it: the canonical link element,
    the JSON-LD script element, and the score block's elements in the layout ``layout``."""

    canonical: str
    json_ld: str
    layout: str
    block: tuple[str, ...]


def film_parts(page: str) -> FilmParts:
    """Cut ``page`` (decoded HTML) to the parts about the film. Raises UnreadablePage."""
    canonical = _CANONICAL.findall(page)
    scripts = [match[0] for match in _JSON_LD.finditer(page) if _is_movie(_json(match[1], "JSON-LD"))]
    if len(canonical) != 1 or len(scripts) != 1:
        raise UnreadablePage(f"{len(canonical)} canonical links, {len(scripts)} JSON-LD Movie objects")
    found = [name for name, (marker, _, _) in LAYOUTS.items() if marker.search(page)]
    if len(found) != 1:
        raise UnreadablePage(f"score blocks of {len(found)} layouts {found}")
    return FilmParts(canonical[0], scripts[0], found[0], LAYOUTS[found[0]][1](page))


def read_page(body: bytes, path: str) -> FilmScores:
    """The scores the page ``body`` (the copy's bytes, decoded from their transfer encoding)
    shows for the film at ``path`` (``m/<slug>``). Raises UnreadablePage."""
    try:
        page = body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UnreadablePage(f"not UTF-8: {error}") from error
    parts = film_parts(page)
    about = urlparse(html_text.unescape(_match(r'href="([^"]*)"', parts.canonical)[1])).path.rstrip("/")
    if about != f"/{path}":
        raise UnreadablePage(f"the page is {about}, not /{path}")
    movie = _json(_JSON_LD.fullmatch(parts.json_ld)[1], "JSON-LD")
    block = LAYOUTS[parts.layout][2](parts.block)
    _check_rating(movie.get("aggregateRating"), block)     # absent before a film's first reviews
    return FilmScores(html_text.unescape(_at(movie, "name")).strip(), block.tomatometer,
                      block.review_count, block.certified, block.audience_score, block.audience_count,
                      block.audience_verified, block.audience_certified)


def _check_rating(rating: Any, block: _Block) -> None:
    """The JSON-LD rating must say what the score block shows. It is the Tomatometer and its
    review count on most pages, and the audience score on some (``AudienceScore``: Dunkirk's page
    of 2024-05-01 rates 81 of 5,480 audience reviews, its Tomatometer being 92 of 473), so it
    checks the block and never stands in for it."""
    if rating is None:
        return
    value = _integer(rating.get("ratingValue"))    # absent while the film has no score
    name = _at(rating, "name")
    if name == "Tomatometer":
        shown = (value, _integer(_at(rating, "reviewCount")) if value is not None else None)
        printed = (block.tomatometer, block.review_count)
    elif name == "AudienceScore":
        shown, printed = (value,), (block.audience_score,)
    else:
        raise UnreadablePage(f"JSON-LD rating named {name!r}")
    if shown != printed:
        raise UnreadablePage(f"JSON-LD {name} {shown}, score block {printed}")


def _base(score: int, data: Any) -> int:
    """The number of ratings an audience score is computed from, likedCount + notLikedCount of
    the page's data for it (whose score must be the one shown). RT's own rating count (printed
    "User Ratings: 47,580", later banded "25,000+ Ratings") is larger for films rated before 2019:
    The Mummy (2017) on 2019-11-13 shows 35% of 47,580, and 4,906 liked of 14,009 is the 35%."""
    shown = _integer(data.get("score", data.get("value"))) if isinstance(data, dict) else None
    liked, not_liked = _integer(_at(data, "likedCount")), _integer(_at(data, "notLikedCount"))
    if shown != score or liked is None or not_liked is None:
        raise UnreadablePage(f"audience score {score} shown, its data {shown} of {liked}+{not_liked}")
    return liked + not_liked


# --- the "tmeter" panel (captures of 2017 and 2018) ------------------------------------------
# All critics' numbers, then top critics', then the audience panel, up to the sponsorship slot
# under them (from 2018-11 some pages put the consensus line between critics and audience).
# Before a film's release the audience panel counts "Want to See" instead of a score.

def _panel_parts(page: str) -> tuple[str, ...]:
    return (_between(page, '<div id="all-critics-numbers"', '<div id="tomatometer_sponsorship_ad"'),)


def _panel(parts: tuple[str, ...]) -> _Block:
    (panel,) = parts
    critics = _between(panel, '<div id="all-critics-numbers"', '<div id="top-critics-numbers"')
    icon = _one(r'<span class="meter-tomato icon big medium-xs ([a-z_-]+) pull-left"></span>', critics)
    tomatometer = _integer(_one(r'<span class="meter-value superPageFontColor"><span>(\d+)</span>%</span>', critics))
    counted = _integer(_one(r'Reviews Counted: </span><span>([\d,]+)</span>', critics))
    block = _Block(tomatometer, counted, None if tomatometer is None else _certified(icon))
    audience = _between(panel, '<div class="col-sm-8 col-xs-12 audience-panel">', '<div id="tomatometer_sponsorship_ad"')
    heading = _one(r'<h3 class="scoreTitle superPageFontColor">\s*([A-Za-z ]+?)\s*<', audience)
    if heading == "Want to See":       # before release: the share of users who want to see it
        return block
    if heading != "AUDIENCE SCORE":
        raise UnreadablePage(f"audience panel headed {heading!r}")
    score = _integer(_one(r'<div class="meter-value">\s*<span[^>]*>(\d+)%</span>', audience))
    if score is None:
        return block
    # The panel prints "User Ratings", RT's rating count, not the score's base (see _base), so
    # the count stays None. Verified audience scores began in 2019: this one is of all users.
    return _Block(*_critics(block), score, None, False)


# --- the "mop-ratings-wrap" row and its score info (captures of 2019 and 2020) ---------------
# Two arrangements: in 2019-03 the audience half is a plain half whose count reads "User
# Ratings: </strong><small>1,831,565"; by 2019-10 it is classed "audience-score" and reads
# "Verified Ratings: 2,868" or "User Ratings: ...". Captures of late 2019-05 and early 2019-06
# show the Tomatometer half only (AudienceNotInCopy). The page's score info gives the audience
# score's base by 2019-06, not in 2019-03.

def _mop_parts(page: str) -> tuple[str, ...]:
    row = _between(page, '<section class="mop-ratings-wrap__row', "</section>")
    info = _one(r"(root\.RottenTomatoes\.context\.scoreInfo = \{.*?\};)(?:\n|$)", page)
    return (row,) if info is None else (row, info)


def _mop(parts: tuple[str, ...]) -> _Block:
    row, *info = parts
    critics, *rest = row.split('<div class="mop-ratings-wrap__half')[1:]
    icon = _one(r'mop-ratings-wrap__icon meter-tomato icon big medium-xs ([a-z_-]+)"', critics)
    tomatometer = _integer(_one(r'<span class="mop-ratings-wrap__percentage">\s*(\d+)%', critics))
    counted = _integer(_one(r'(?:Total Count|Reviews Counted): </strong>\s*<small class="mop-ratings-wrap__text--small">'
                            r'\s*([\d,]+)', critics))
    block = _Block(tomatometer, counted, None if tomatometer is None else _certified(icon))
    data = _json(_match(r"= (\{.*\});$", info[0])[1], "score info") if info else {}
    # The score info states the Tomatometer and its certification too: it must agree with the
    # icon (whose class reads "certified_fresh" in 2019 and "certified-fresh" by 2020-11).
    stated = data.get("tomatometerAllCritics", {})
    if _integer(stated.get("score")) is not None and \
            (_integer(stated["score"]), _at(stated, "certified")) != (tomatometer, block.certified):
        raise UnreadablePage(f"row shows {tomatometer} certified {block.certified}, score info "
                             f"{stated['score']} certified {stated['certified']}")
    # Avengers: Endgame shows 92 on 2019-04-28 and 90 on 2019-06-07; its copies of 2019-05-26 and
    # 2019-06-02 have no audience half: those pages fetched the score in the browser (their
    # router lists /napi/audienceScore/:id), and the crawler kept only the HTML.
    if not rest:
        raise AudienceNotInCopy("no audience half in the score row")
    (audience,) = rest
    if not re.search(r'<h3 class="mop-ratings-wrap__title[^"]*">\s*Audience Score\b', audience):
        raise UnreadablePage(f"second half {audience[:60]!r}")
    score = _integer(_one(r'<span class="mop-ratings-wrap__percentage[^"]*">\s*(\d+)%', audience))
    if score is None:                  # "Coming soon": no audience score before release
        return block
    verified = _match(r"(Verified|User) Ratings:", audience)[1] == "Verified"
    shown = data.get("audienceVerified" if verified else "audienceAll")
    return _Block(*_critics(block), score, None if shown is None else _base(score, shown), verified)


# --- the <score-board> element and its score details (captures of 2021-02 to 2024-04) --------

def _board_parts(page: str) -> tuple[str, ...]:
    tag = _one(r"(<score-board(?:-deprecated)?\b.*?</score-board(?:-deprecated)?>)", page)
    details = _one(r'(<script id="(?:score-details-json|scoreDetails)" type="application/json">.*?</script>)', page)
    if tag is None:
        raise UnreadablePage("no score-board element")
    return (tag,) if details is None else (tag, details)


def _board(parts: tuple[str, ...]) -> _Block:
    tag, *details = parts
    opening, inner = _match(r"<score-board(?:-deprecated)?\b([^>]*)>(.*)", tag).groups()
    attributes = dict(re.findall(r'([a-z]+)="([^"]*)"', opening))
    tomatometer = _integer(_at(attributes, "tomatometerscore"))
    counted = _integer(_link(inner, "critics-count")[1].removesuffix(" Reviews")) if tomatometer is not None else None
    block = _Block(tomatometer, counted, None if tomatometer is None else _certified(_at(attributes, "tomatometerstate")))
    score = _integer(_at(attributes, "audiencescore"))
    if score is None:
        return block
    # The kind of the score shown is in the link under it, to the reviews of that kind:
    # "type=verified_audience" or "type=user". Its banded count names the kind only from about
    # 2021-03 ("50+ Verified Ratings"); before, it reads "2,500+ Ratings" for either kind (Wonder
    # Woman 1984 on 2021-02-08 shows its verified score 74 so, its score of all users being 43).
    # A label that names the kind must agree with the link.
    href, label = _link(inner, "audience-count")
    kind = _match(r"[?&]type=([a-z_]+)", href)[1]
    if kind not in ("verified_audience", "user"):
        raise UnreadablePage(f"audience link type={kind}")
    verified = kind == "verified_audience"
    if "Verified" in label and not verified:
        raise UnreadablePage(f"audience label {label!r}, link type={kind}")
    if not details:
        raise UnreadablePage("an audience score without the page's score details")
    modal = _at(_json(_match(r"<script[^>]*>(.*)</script>", details[0])[1], "score details"), "modal")
    count = _base(score, _at(modal, "audienceScoreVerified" if verified else "audienceScoreAll"))
    return _Block(*_critics(block), score, count, verified)


def _link(inner: str, slot: str) -> tuple[str, str]:
    """The href and the text of the score-board's link in ``slot`` (``critics-count`` or
    ``audience-count``)."""
    attributes, text = _match(rf'<a\b([^>]*\bslot="{slot}"[^>]*)>\s*([^<]*?)\s*</a>', inner).groups()
    return html_text.unescape(_match(r'\bhref="([^"]*)"', attributes)[1]), text


# --- <media-scorecard> and its JSON (captures from 2024-05) ----------------------------------

def _scorecard_parts(page: str) -> tuple[str, ...]:
    return (_one(r'(<script\s+id="media-scorecard-json"[^>]*>.*?</script>)', page),)


def _scorecard(parts: tuple[str, ...]) -> _Block:
    card = _json(_match(r"<script[^>]*>(.*)</script>", parts[0])[1], "scorecard")
    # Before a film has scores the card leaves them out: no "score" (A Minecraft Movie on
    # 2025-03-31, with 0 reviews), or no criticsScore and audienceScore at all (Superman on
    # 2024-05-20). The JSON-LD check still applies: it rates no Tomatometer on those pages.
    critics, audience = card.get("criticsScore", {}), card.get("audienceScore", {})
    tomatometer = _integer(critics.get("score"))
    block = _Block(tomatometer, _integer(_at(critics, "reviewCount")) if tomatometer is not None else None,
                   _at(critics, "certified") if tomatometer is not None else None)
    score = None if _at(card, "hideAudienceScore") else _integer(audience.get("score"))
    if score is None:
        return block
    if _at(audience, "scoreType") not in ("ALL", "VERIFIED"):
        raise UnreadablePage(f"audience score type {audience['scoreType']!r}")
    # The audience score's own certified badge is in the card from 2024-07-27 (in the captures
    # read); before, the key is absent and the page shows no badge.
    return _Block(*_critics(block), score, _base(score, audience), audience["scoreType"] == "VERIFIED",
                  audience.get("certified"))


# Each layout's marker, which no page of another layout carries, how to find its parts and how
# to read them.
LAYOUTS: dict[str, tuple[re.Pattern[str], Callable[[str], tuple[str, ...]], Callable[[tuple[str, ...]], _Block]]] = {
    "tmeter-panel": (re.compile(r'<div id="all-critics-numbers"'), _panel_parts, _panel),
    "mop-ratings-wrap": (re.compile(r'<section class="mop-ratings-wrap__row'), _mop_parts, _mop),
    "score-board": (re.compile(r"<score-board(?:-deprecated)?\b"), _board_parts, _board),
    "media-scorecard": (re.compile(r'<script\s+id="media-scorecard-json"'), _scorecard_parts, _scorecard),
}


def _certified(state: str | None) -> bool:
    """Certified Fresh from the Tomatometer's icon class or state: "certified_fresh" in the panel
    and the 2019 row, "certified-fresh" in the row by 2020-11 and on the score-board. A state
    other than these, "fresh" and "rotten" is not read."""
    if state not in ("certified_fresh", "certified-fresh", "fresh", "rotten"):
        raise UnreadablePage(f"Tomatometer state {state!r}")
    return state.startswith("certified")


def _critics(block: _Block) -> tuple[int | None, int | None, bool | None]:
    return block.tomatometer, block.review_count, block.certified


def _between(text: str, start: str, end: str) -> str:
    """``text`` from ``start`` through the first ``end`` after it."""
    begin = text.find(start)
    stop = text.find(end, begin + len(start))
    if begin < 0 or stop < 0:
        raise UnreadablePage(f"no {start!r} .. {end!r}")
    return text[begin:stop + len(end)]


def _one(pattern: str, text: str) -> str | None:
    """The one match of ``pattern``'s group in ``text``, None when there is none."""
    found = re.findall(pattern, text, re.DOTALL)
    if len(found) > 1:
        raise UnreadablePage(f"{len(found)} matches of {pattern!r}")
    return found[0] if found else None


def _match(pattern: str, text: str) -> re.Match[str]:
    match = re.search(pattern, text, re.DOTALL)
    if match is None:
        raise UnreadablePage(f"no match of {pattern!r}")
    return match


def _integer(value: Any) -> int | None:
    """A count or percent as the page gives it (93, "93", "1,234"); None when it is empty."""
    if value is None or value == "":
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).replace(",", "")
    if not text.isdigit():
        raise UnreadablePage(f"not a whole number: {value!r}")
    return int(text)


def _json(text: str, what: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as error:
        raise UnreadablePage(f"{what} does not parse: {error}") from error


def _at(data: Any, key: str) -> Any:
    """``data[key]`` of a page's JSON or attributes; a missing key is an unreadable page."""
    if not isinstance(data, dict) or key not in data:
        raise UnreadablePage(f"no {key!r}")
    return data[key]


def _is_movie(data: Any) -> bool:
    return isinstance(data, dict) and data.get("@type") == "Movie"
