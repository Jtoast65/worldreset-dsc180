"""Lightweight SPEC factory for the three UCDP Sources; imports no parser."""
from worldreset.adapters.spec import PayloadShape, SourceSpec, field


def title(record):
    p = record.payload
    return f"UCDP {p.get('event_id', '')} {p.get('country', '')} since {p.get('since', '')}"


def spec(source_id, adapter, name):
    return SourceSpec(
        source_id=source_id, adapter=adapter, title=title,
        shape=PayloadShape('values', url_fields=('provenance.url',)),
        catalog={
            'name': name, 'topics': ['conflict', 'violence', 'events'],
            'purpose': 'UCDP event Vintages as a table with keyword lookup. Latest visible values '
                       'per event; use until for an earlier As-of time. A since filter names '
                       'the release where a value changed. Recovered captures are not verified '
                       'first prints; named-release counts must respect declared coverage.',
            'fields': {
                'event_id': field('string', 'Persistent ucdp:{id} event key'),
                'since': field('string', 'Provider release from which this row holds its values'),
                'country_id': field('integer', 'Gleditsch-Ward country code'),
                'country': field('string', 'Provider country label', match='contains'),
                'date_start': field('string', 'Event interval start', fmt='date'),
                'date_end': field('string', 'Event interval end', fmt='date'),
                'year': field('integer', 'Provider event year'),
                'type_of_violence': field('integer', '1 state, 2 non-state, 3 one-sided violence'),
                'code_status': field('string', 'Provider coding status, when supplied'),
                'best': field('integer', 'Best fatality estimate', unit='people')},
            'time_semantics': 'Verified public archive evidence only; local download time '
                              'never gates Records. Monthly no earlier than '
                              'the next-month 20th at 23:59:59 Europe/Stockholm. Historical '
                              'availability remains a Gap without public evidence.',
            'versions': 'replace', 'version_fields': ['since'], 'form': 'table',
            'table': {'columns': [('event', 'event_id'), ('country', 'country'),
                                  ('start', 'date_start'), ('end', 'date_end'),
                                  ('best', 'best'), ('since', 'since'), ('headline', 'text')],
                      'constants': [], 'order': ['date_start', 'event_id']}})
