"""Four versioned, fail-closed extractors for CDC's cumulative measles counter.

Only HTML text and CDC's explicit last_updated property are evidence. Scripts, charts,
open-graph times, last-reviewed dates, and external module values are never read as counts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from html.parser import HTMLParser

from .evidence import EvidenceError

DATE = r'(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}'
NUMBER = r'(?:\d{1,3}(?:,\d{3})+|\d+)'


class Page(HTMLParser):
    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.updated_meta = []
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None
        self.skip = 0
        self.redirect = False
        self.feed(body.decode('utf-8-sig', errors='strict'))
        self.text = re.sub(r'\s+', ' ', ' '.join(self.parts)).strip()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('script', 'style', 'noscript'):
            self.skip += 1
        if tag == 'meta':
            if attrs.get('property', '').lower() == 'cdc:last_updated':
                self.updated_meta.append(attrs.get('content', ''))
            if attrs.get('http-equiv', '').lower() == 'refresh':
                self.redirect = True
        if tag == 'table':
            self.table = []
        elif tag == 'tr' and self.table is not None:
            self.row = []
        elif tag in ('td', 'th') and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript') and self.skip:
            self.skip -= 1
        if tag in ('td', 'th') and self.cell is not None:
            self.row.append(re.sub(r'\s+', ' ', ' '.join(self.cell)).strip())
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == 'table' and self.table is not None:
            self.tables.append(self.table)
            self.table = None

    def handle_data(self, text):
        if not self.skip:
            self.parts.append(text)
            if self.cell is not None:
                self.cell.append(text)


def day(text):
    try:
        return datetime.strptime(re.sub(r'\s+', ' ', text.strip()), '%B %d, %Y').replace(tzinfo=UTC).date()
    except ValueError as error:
        raise EvidenceError('invalid_page_date') from error


def unique(values, code):
    values = set(values)
    if len(values) != 1:
        raise EvidenceError(code)
    return values.pop()


def updated_on(page):
    visible = re.findall(r'(?:Updated on|Page last updated\s*:)\s*(' + DATE + ')',
                         page.text, flags=re.IGNORECASE)
    values = [day(value) for value in [*visible, *page.updated_meta]]
    return unique(values, 'missing_or_conflicting_update_day')


@dataclass(frozen=True)
class Counter:
    reporting_year: int
    cumulative_cases: int
    as_of: date
    updated_on: date
    extractor: str

    def payload(self):
        return {'reporting_year': self.reporting_year, 'cumulative_cases': self.cumulative_cases,
                'as_of': self.as_of.isoformat(), 'updated_on': self.updated_on.isoformat(),
                'extractor': self.extractor, 'unit': 'cases'}


def table_2017_2018(page, updated):
    candidates = []
    for table in page.tables:
        if not any(row == ['Year', 'Cases'] for row in table):
            continue
        for row in table:
            if len(row) != 2:
                continue
            match = re.fullmatch(r'(201[78])\s*(\*+)', row[0])
            if not match or int(match[1]) != updated.year:
                continue
            if not re.fullmatch(NUMBER, row[1]):
                raise EvidenceError('invalid_case_count')
            marker = re.escape(match[2])
            dates = re.findall(r'(?<!\*)' + marker + r'\s*Cases as of\s+(' + DATE + ')',
                               page.text, re.IGNORECASE)
            cutoff = unique([day(d) for d in dates], 'ambiguous_table_cutoff')
            count = int(row[1].replace(',', ''))
            # Where present, the main narrative must agree with the table, not overwrite it.
            narrative = re.findall(r'From January 1 to (' + DATE + r'),\s*(' + NUMBER +
                                   r')\s+people from', page.text, re.IGNORECASE)
            for d, n in narrative:
                if day(d).year == updated.year and (day(d), int(n.replace(',', ''))) != (cutoff, count):
                    raise EvidenceError('table_narrative_conflict')
            candidates.append((cutoff, count))
    return unique(candidates, 'unparsed_2017_2018_table'), 'table-2017-2018-v1'


def narrative_2019(page, updated):
    matches = re.findall(r'From January 1 to (' + DATE + r'),\s*(' + NUMBER +
                         r')\s*\**\s*individual cases of measles (?:have been|were) confirmed',
                         page.text, re.IGNORECASE)
    candidates = [(day(d), int(n.replace(',', ''))) for d, n in matches if day(d).year == 2019]
    return unique(candidates, 'unparsed_2019_narrative'), 'from-january-2019-v1'


def as_of_2020_2024(page, updated):
    patterns = [
        r'As of (' + DATE + r'),\s*there have been\s+(' + NUMBER + r')\s+confirmed cases',
        r'As of (' + DATE + r'),\s*(?:a total of\s+)?(' + NUMBER +
        r')\s+(?:confirmed\s+)?(?:measles cases|cases of measles)\s+(?:were|have been) reported',
    ]
    matches = [pair for pattern in patterns for pair in re.findall(pattern, page.text, re.IGNORECASE)]
    candidates = [(day(d), int(n.replace(',', ''))) for d, n in matches
                  if day(d).year == updated.year]
    return unique(candidates, 'unparsed_2020_2024_as_of'), 'as-of-2020-2024-v1'


def confirmed_2025_onward(page, updated):
    matches = re.findall(r'As of (' + DATE + r'),\s*(?:a total of\s+)?(' + NUMBER +
                         r')\s+confirmed\s*\*\s*measles cases were reported', page.text, re.IGNORECASE)
    candidates = [(day(d), int(n.replace(',', ''))) for d, n in matches
                  if day(d).year == updated.year]
    return unique(candidates, 'unparsed_2025_onward_confirmed'), 'confirmed-2025-onward-v1'


def parse_page(body):
    try:
        page = Page(body)
    except (UnicodeError, ValueError) as error:
        raise EvidenceError('invalid_html_encoding') from error
    if page.redirect:
        raise EvidenceError('soft_redirect')
    if re.search(r'page (?:not found|you (?:are looking for|requested).*not)', page.text, re.IGNORECASE):
        raise EvidenceError('soft_404')
    if 'Measles Cases' not in page.text and 'Measles cases' not in page.text:
        raise EvidenceError('not_measles_page')
    updated = updated_on(page)
    if updated.year in (2017, 2018):
        extract = table_2017_2018
    elif updated.year == 2019:
        extract = narrative_2019
    elif 2020 <= updated.year <= 2024:
        extract = as_of_2020_2024
    elif updated.year >= 2025:
        extract = confirmed_2025_onward
    else:
        raise EvidenceError('unsupported_page_era')
    (cutoff, count), version = extract(page, updated)
    if cutoff > updated:
        raise EvidenceError('cutoff_after_update')
    return Counter(cutoff.year, count, cutoff, updated, version)
