"""CDC measles national cumulative counts; one page version per update day."""
from worldreset.adapters.spec import PayloadShape, SourceSpec, field


def title(record):
    p = record.payload
    return f"CDC measles {p.get('reporting_year')}: {p.get('cumulative_cases')} cases, updated {p.get('updated_on')}"


SPEC = SourceSpec(
    source_id='cdc-measles-counter', adapter='CdcMeaslesCounterAdapter',
    catalog={
        'name': 'CDC measles cumulative case counter',
        'topics': ['health', 'measles', 'cases'],
        'purpose': 'National cumulative measles case counts as CDC reported them in each page version.',
        'fields': {
            'reporting_year': field('integer', 'Year to which the cumulative cases belong'),
            'cumulative_cases': field('integer', 'National cumulative case count', unit='cases'),
            'as_of': field('string', 'CDC reporting cutoff; never gates visibility', fmt='date'),
            'updated_on': field('string', 'Page update date in America/New_York', fmt='date'),
            'capture_url': field('string', 'Exact Wayback id_ replay used as evidence'),
            'extractor': field('string', 'Version of the era-specific HTML extractor'),
            'unit': field('string', 'Counting unit: cases'),
        },
        'time_semantics': 'End of the page update day in America/New_York, with same-digest '
                          'Wayback evidence captured on or after that local day.',
        'versions': 'replace', 'version_fields': ['updated_on'], 'form': 'table',
        'table': {
            'columns': [('year', 'reporting_year'), ('cases', 'cumulative_cases'),
                        ('as of', 'as_of'), ('updated', 'updated_on'), ('capture', 'capture_url')],
            'constants': ['unit'], 'order': ['reporting_year', 'updated_on'],
        },
    },
    title=title, shape=PayloadShape('values', url_fields=('capture_url',)),
)
