"""Versioned primary-count and FluView supporting-evidence extractors; no live modules."""
from __future__ import annotations

import csv
import io
import re
from datetime import UTC, datetime
from html.parser import HTMLParser

from .evidence import EvidenceError


class Page(HTMLParser):
    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.parts, self.tables, self.meta = [], [], {}
        self.table = self.row = self.cell = None
        self.skip = 0
        self.redirect = False
        try:
            self.html = body.decode('utf-8-sig')
            self.feed(self.html)
        except UnicodeError as error:
            raise EvidenceError('invalid_html_encoding') from error
        self.text = clean(' '.join(self.parts))
        if self.redirect:
            raise EvidenceError('soft_redirect')
        if re.search(r'page not found|the page you requested was not found', self.text, re.IGNORECASE):
            raise EvidenceError('soft_404')

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('script', 'style', 'noscript'):
            self.skip += 1
        if tag == 'meta':
            key = attrs.get('property', '')
            if key.startswith('cdc:'):
                self.meta.setdefault(key, []).append(attrs.get('content', ''))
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
            self.row.append(clean(' '.join(self.cell)))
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


def clean(text):
    return re.sub(r'\s+', ' ', text).strip()


def unique(values, code):
    values = set(values)
    if len(values) != 1:
        raise EvidenceError(code)
    return values.pop()


def declared_day(page, field, optional=False):
    values = page.meta.get(field, [])
    if not values and optional:
        return None
    value = unique(values, 'missing_or_conflicting_' + field.removeprefix('cdc:'))
    try:
        return datetime.strptime(value, '%B %d, %Y').replace(tzinfo=UTC).date()
    except ValueError as error:
        raise EvidenceError('invalid_declared_date') from error


def number(value):
    if not re.fullmatch(r'(?:\d{1,3}(?:,\d{3})+|\d+)', value.strip()):
        raise EvidenceError('invalid_case_count')
    return int(value.replace(',', ''))


def section(page, heading):
    headings = list(re.finditer(r'<h([1-6])\b[^>]*>(.*?)</h\1>', page.html, re.IGNORECASE | re.DOTALL))
    matches = []
    for index, match in enumerate(headings):
        title = Page(match[2].encode()).text
        if not re.fullmatch(heading, title, re.IGNORECASE):
            continue
        stop = len(page.html)
        for later in headings[index + 1:]:
            if int(later[1]) <= int(match[1]):
                stop = later.start()
                break
        matches.append(page.html[match.end():stop])
    return Page(unique(matches, 'missing_or_ambiguous_section').encode())


def parse_primary_page(body):
    page = Page(body)
    if not re.search(r'H5(?:N1)?\s+(?:Bird|bird) [Ff]lu', page.text):
        raise EvidenceError('not_h5_page')
    updated = declared_day(page, 'cdc:last_updated', optional=True)
    early = re.findall(r'Total Reported Human Cases in the United States:\s*(\d+)\s*\(since (202[24])\)', page.text)
    if early:
        count, year = unique(early, 'ambiguous_primary_count')
        payload = {'cumulative_cases': number(count), 'count_window': f'since_{year}',
                   'case_definition': 'reported', 'extractor': 'h5-inline-total-2024-v1'}
    else:
        block = section(page, r'Confirmed human case summary during the 2024 outbreak, by state and exposure source')
        tables = [t for t in block.tables if any('State Total' in cell for r in t for cell in r)]
        if len(tables) != 1:
            raise EvidenceError('unparsed_primary_table')
        rows = tables[0]
        totals = [r for r in rows if r and r[0] == 'Source Total']
        if len(totals) != 1:
            raise EvidenceError('unparsed_primary_table')
        count = number(totals[0][-1])
        state_rows = [r for r in rows if r and r[0] != 'Source Total'
                      and len(r) == len(totals[0]) and all(re.fullmatch(r'\d+', c) for c in r[1:])]
        if not state_rows or sum(number(r[-1]) for r in state_rows) != count:
            raise EvidenceError('primary_table_total_mismatch')
        if any(sum(number(c) for c in r[1:-1]) != number(r[-1]) for r in state_rows):
            raise EvidenceError('primary_table_total_mismatch')
        if any(sum(number(r[col]) for r in state_rows) != number(totals[0][col])
               for col in range(1, len(totals[0]))):
            raise EvidenceError('primary_table_total_mismatch')
        payload = {'cumulative_cases': count, 'count_window': 'since_2024',
                   'case_definition': 'confirmed', 'extractor': 'h5-state-table-2024-v1'}
    return payload, updated


def parse_module(body):
    try:
        reader = csv.DictReader(io.StringIO(body.decode('utf-8-sig'), newline=''))
        if reader.fieldnames != ['Label', 'Text', 'Data']:
            raise EvidenceError('unknown_module_schema')
        rows = list(reader)
    except (UnicodeError, csv.Error) as error:
        raise EvidenceError('invalid_csv') from error
    if any(None in r or any(v is None for v in r.values()) for r in rows):
        raise EvidenceError('invalid_csv_row')
    counts = [r['Data'] for r in rows if r['Label'] == 'Cases in the U.S.']
    if len(counts) != 1:
        raise EvidenceError('missing_or_duplicate_module_total')
    return {'cumulative_cases': number(counts[0]), 'count_window': 'module_native_total',
            'case_definition': 'module_cases_in_us', 'native_label': 'Cases in the U.S.',
            'extractor': 'h5-data-bites-csv-v1'}


def parse_fluview(body):
    page = Page(body)
    published = declared_day(page, 'cdc:first_published')
    updated = declared_day(page, 'cdc:last_updated', optional=True)
    # A known later edit is not proof that its wording appeared on first publication.
    if updated is not None and updated != published:
        raise EvidenceError('fluview_revised_since_first_publication')
    block = section(page, r'Novel Influenza A Virus(?:es)?')
    # Keep only H5-bearing paragraphs. Never interpret the laboratory specimen table as cases.
    paragraphs = [Page(raw.encode()).text for raw in re.findall(r'<p\b[^>]*>(.*?)</p>', block.html, re.IGNORECASE | re.DOTALL)]
    mentions = [p for p in paragraphs if re.search(r'\bH5(?:N1)?\b', p)]
    if not mentions:
        raise EvidenceError('no_h5_mention')
    return {'mention': '\n\n'.join(mentions), 'first_published': published.isoformat(),
            'extractor': 'fluview-novel-influenza-h5-v1'}, published
