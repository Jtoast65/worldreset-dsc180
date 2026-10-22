"""Publication evidence for individual MMWR weeks; no week-end delay estimates."""

from __future__ import annotations

import io
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from pypdf import PdfReader

from .parser import ParseError, clean, disease, week_end

ZONE = "America/New_York"
LICENSE = "cdc-us-government:public-domain:attribution-no-endorsement"


class Page(HTMLParser):
    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.meta, self.links, self.parts = {}, [], []
        self.active = None
        self.feed(body.decode("utf-8"))
        self.text = clean(" ".join(self.parts))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            key = attrs.get("name", attrs.get("property"))
            if key:
                self.meta.setdefault(key, []).append(attrs.get("content", ""))
        if tag == "a":
            self.active = [attrs.get("href", ""), "", attrs.get("id", "")]

    def handle_data(self, value):
        self.parts.append(value)
        if self.active is not None:
            self.active[1] += value

    def handle_endtag(self, tag):
        if tag == "a" and self.active is not None:
            self.links.append(tuple(self.active))
            self.active = None

    def one(self, key):
        values = set(self.meta.get(key, []))
        if len(values) != 1:
            raise ParseError("missing_or_conflicting_publication_metadata")
        return values.pop()


def title_period(title):
    match = re.search(r"weeks? ending\s+([A-Za-z]+ \d{1,2},? \d{4})", title, re.IGNORECASE)
    wm = re.search(r"\(Week\s+(\d{1,2})\)", title, re.IGNORECASE)
    if not match or not wm:
        # MMWR uses '(2nd week)' after the week-ending date.
        wm = re.search(r"\((\d{1,2})(?:st|nd|rd|th) week\)", title, re.IGNORECASE)
    if not match or not wm:
        raise ParseError("missing_release_week")
    day = datetime.strptime(match[1].replace(",", ""), "%B %d %Y").replace(tzinfo=UTC).date()
    week = int(wm[1])
    years = [
        y
        for y in (day.year - 1, day.year, day.year + 1)
        if 1 <= week <= 53 and _is_week_end(y, week, day)
    ]
    if len(years) != 1:
        raise ParseError("release_week_mismatch")
    return years[0], week


def _is_week_end(year, week, day):
    try:
        return week_end(year, week) == day
    except ParseError:
        return False


def stacks_listing(body, base_url):
    page = Page(body)
    items = {}
    following = None
    for href, title, element_id in page.links:
        if re.fullmatch(r"/view/cdc/\d+", href) and "weekly cases" in title.lower():
            try:
                year, week = title_period(clean(title))
            except ParseError:
                continue
            items[urljoin(base_url, href)] = {"year": year, "week": week, "title": clean(title)}
        if element_id == "nextPage":
            following = urljoin(base_url, href)
            if (
                urlsplit(following).netloc != "stacks.cdc.gov"
                or urlsplit(following).path != "/cbrowse"
            ):
                raise ParseError("invalid_stacks_pagination")
    if "showing-results-span" not in body.decode("utf-8"):
        raise ParseError("unrecognized_stacks_listing")
    return items, following


def date_value(value):
    for fmt in ("%Y/%m/%d", "%m/%d/%Y", "%Y-%m-%d", "%B %d, %Y", "%B %d %Y"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=UTC).date()
        except ValueError:
            pass
    raise ParseError("invalid_publication_day")


def mmwr_day(body, year, week):
    page = Page(body)
    if title_period(page.text) != (year, week):
        raise ParseError("release_week_mismatch")
    # Never use the current site's migration date, review date or last_updated.
    value = page.one("article:published_time")
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            raise ValueError("no zone")
        day = dt.astimezone(ZoneInfo(ZONE)).date()
    except ValueError:
        day = date_value(value)
    if day <= week_end(year, week):
        raise ParseError("publication_before_week_end")
    return day, "mmwr_article_published_time"


def stacks_info(body, url):
    page = Page(body)
    title = page.one("citation_title")
    year, week = title_period(title)
    if page.one("citation_fulltext_html_url") != url:
        raise ParseError("publication_origin_mismatch")
    pdf_url = page.one("citation_pdf_url")
    identifier = url.rsplit("/", 1)[-1]
    if pdf_url != f"{url}/cdc_{identifier}_DS1.pdf":
        raise ParseError("pdf_origin_mismatch")
    return page, year, week, title, pdf_url


def stacks_day(body, pdf_body, url, year, week):
    page, found_year, found_week, title, _ = stacks_info(body, url)
    if (found_year, found_week) != (year, week):
        raise ParseError("release_week_mismatch")
    try:
        reader = PdfReader(io.BytesIO(pdf_body))
        text = "\n".join(p.extract_text() or "" for p in reader.pages)
        if title_period(clean(text)) != (year, week):
            raise ParseError("pdf_week_mismatch")
        if year >= 2025:
            created = reader.metadata.creation_date
            if created is None or created.tzinfo is None:
                raise ParseError("missing_or_ambiguous_pdf_creation_date")
            day = created.astimezone(ZoneInfo(ZONE)).date() + timedelta(days=1)
            basis = "pdf_creation_local_day_plus_one"
        else:
            day = date_value(page.one("citation_publication_date"))
            basis = "stacks_citation_publication_date"
    except ParseError:
        raise
    except Exception as error:
        raise ParseError("invalid_publication_pdf") from error
    if day < week_end(year, week) + timedelta(days=3):
        raise ParseError("implausible_publication_day")
    return day, basis, title, text


def covers(label, title, pdf_text, national=False):
    if national and "infrequently reported" in title.lower():
        return True

    def words(text):
        return re.sub(r"[^a-z0-9]+", " ", disease(text)).strip()

    # Multi-level PDF headings may print "Measles / Imported / Indigenous" in separate
    # columns. Match only the heading block, excluding correction notices and footnotes.
    starts = list(re.finditer(r"Reporting\s+Area", pdf_text, re.IGNORECASE))
    for start in starts:
        tail = pdf_text[start.end() :]
        stop = re.search(
            r"^(?:U\.S\.\s+Residents|US RESIDENTS|UNITED STATES|United States)\b",
            tail,
            re.MULTILINE,
        )
        if stop:
            heading = words(tail[: stop.start()])
            normalized = words(label)
            if " " + normalized + " " in " " + heading + " ":
                return True
            if normalized in {"measles imported", "measles indigenous"} and re.search(
                r"\bmeasles (?:imported indigenous|indigenous imported)\b", heading
            ):
                return True
    return " " + words(label) + " " in " " + words(title.split("(Week")[0]) + " "
