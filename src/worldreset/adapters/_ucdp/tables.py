"""Read native CSV/ZIP variants, preserving provider values and persistent event IDs."""
from __future__ import annotations

import csv
import io
import math
import unicodedata
import zipfile
from datetime import date, datetime
from itertools import chain
from pathlib import Path

CANONICAL = ['id', 'relid', 'year', 'active_year', 'code_status', 'type_of_violence', 'conflict_dset_id', 'conflict_new_id', 'conflict_name', 'dyad_dset_id', 'dyad_new_id', 'dyad_name', 'side_a_dset_id', 'side_a_new_id', 'side_a', 'side_b_dset_id', 'side_b_new_id', 'side_b', 'number_of_sources', 'source_article', 'source_office', 'source_date', 'source_headline', 'source_original', 'where_prec', 'where_coordinates', 'where_description', 'adm_1', 'adm_2', 'latitude', 'longitude', 'geom_wkt', 'priogrid_gid', 'country', 'country_id', 'region', 'event_clarity', 'date_prec', 'date_start', 'date_end', 'deaths_a', 'deaths_b', 'deaths_civilians', 'deaths_unknown', 'best', 'high', 'low', 'gwnoa', 'gwnob']
INTS = {'id', 'year', 'active_year', 'type_of_violence', 'conflict_new_id', 'dyad_new_id', 'side_a_new_id', 'side_b_new_id', 'number_of_sources', 'where_prec', 'priogrid_gid', 'country_id', 'event_clarity', 'date_prec', 'deaths_a', 'deaths_b', 'deaths_civilians', 'deaths_unknown', 'best', 'high', 'low'}


def text(value: str) -> str:
    return unicodedata.normalize('NFC', ''.join(
        c for c in value if c not in '\u200b\ufeff' and (ord(c) >= 32 or c in '\n\t'))).strip()


def read_rows(path: Path, *, original_filename: str | None = None,
              data: bytes | None = None) -> dict[str, dict]:
    """Validate the whole capture before emitting anything. Unknown columns are retained."""
    data = path.read_bytes() if data is None else data
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            member, = [n for n in z.namelist() if n.lower().endswith('.csv')
                       and '__MACOSX' not in n.split('/') and not Path(n).name.startswith('._')]
            data = z.read(member)
    stream = io.StringIO(data.decode('utf-8-sig'), newline='')
    reader = csv.reader(stream)
    header = next(reader)
    if header[0].isdigit():
        if original_filename != 'GEDEvent_v24_0_1.csv' or len(header) != len(CANONICAL):
            raise ValueError('unknown_headerless_schema')
        reader = chain([header], reader)
        header = CANONICAL
    if len(header) != len(set(header)) or not {'id', 'date_start', 'date_end', 'best'} <= set(header):
        raise ValueError('missing_or_duplicate_columns')
    rows = {}
    for values in reader:
        if len(values) != len(header):
            raise ValueError('malformed_csv_row')
        raw = dict(zip(header, values, strict=True))
        key = raw['id']
        if not key.isdigit() or f'ucdp:{key}' in rows:
            raise ValueError('invalid_or_duplicate_id')
        payload = {}
        for name, value in raw.items():
            if name == '#':
                continue
            if value == '':
                payload[name] = None
            elif name in INTS:
                payload[name] = (int(value.lower() == 'true') if name == 'active_year'
                                 and value.lower() in {'true', 'false'} else int(value))
            elif name in {'latitude', 'longitude'}:
                payload[name] = float(value)
                if not math.isfinite(payload[name]):
                    raise ValueError('nonfinite_coordinate')
            elif name in {'date_start', 'date_end'}:
                payload[name] = datetime.fromisoformat(value).date().isoformat()
            else:
                payload[name] = text(value)
        if payload['date_start'] > payload['date_end']:
            raise ValueError('reversed_event_dates')
        flags = []
        bounds = [payload.get(k) for k in ('low', 'best', 'high')]
        if any(v is None for v in bounds) or not 0 <= bounds[0] <= bounds[1] <= bounds[2]:
            flags.append('fatality_bounds_inconsistent')
        if any('\ufffd' in value for value in values):
            flags.append('replacement_character_in_source')
        lat, lon = payload.get('latitude'), payload.get('longitude')
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            flags.append('coordinates_invalid')
        payload.update(event_id=f'ucdp:{key}', text=payload.get('source_headline'),
                       quality_flags=flags)
        rows[f'ucdp:{key}'] = payload
    if not rows:
        raise ValueError('empty_release_table')
    return rows


def in_window(row: dict, selection: dict) -> bool:
    start = date.fromisoformat(selection['start_day']).isoformat()
    end = date.fromisoformat(selection['end_day']).isoformat()
    if start > end:
        raise ValueError('selection start_day is after end_day')
    return row['date_end'] >= start and row['date_start'] <= end
