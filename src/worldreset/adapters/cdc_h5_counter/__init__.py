"""CDC H5 primary counts and separately dated supporting mentions."""
from worldreset.adapters.spec import PayloadShape, SourceSpec, field


def title(record):
    p = record.payload
    return f"CDC H5 {p.get('route', '')} {p.get('vintage', '')}"


SPEC = SourceSpec(
    source_id='cdc-h5-counter', adapter='CdcH5CounterAdapter', title=title,
    catalog={
        'name': 'CDC H5 human case counter', 'topics': ['health', 'H5', 'bird flu'],
        'purpose': 'Archived primary human case totals and separately dated FluView H5 mentions.',
        'fields': {
            'evidence_role': field('string', 'primary_count or supporting_report; reports never replace counts.'),
            'route': field('string', 'page (2024), module (2025 onward), or fluview supporting report.'),
            'count_window': field('string', 'Native counting window; different windows are separate series.'),
            'case_definition': field('string', 'Native reported, confirmed, or module_cases_in_us definition.'),
            'cumulative_cases': field('integer', 'Native primary US human case total.', unit='cases'),
            'updated_on': field('string', '2024 page cdc:last_updated day.', fmt='date'),
            'first_published': field('string', 'FluView cdc:first_published day.', fmt='date'),
            'vintage': field('string', 'Declared date or module archive timestamp identifying the version.'),
            'mention': field('string', 'H5-bearing paragraphs from the novel-influenza section.', match='contains'),
        },
        'time_semantics': '2024 page: New York end of cdc:last_updated day; 2025+ CSV: exact same-digest capture; FluView: New York end of cdc:first_published day. Ambiguous dates are Gaps.',
        'versions': 'replace', 'version_fields': ['vintage'], 'form': 'table',
        'table': {'columns': [('Role', 'evidence_role'), ('Route', 'route'), ('Vintage', 'vintage'),
                              ('Count or supporting text', 'value')],
                  'order': ['evidence_role', 'route', 'vintage'], 'constants': {}},
    },
    shape=PayloadShape('values', url_fields=('capture_url',)),
)
