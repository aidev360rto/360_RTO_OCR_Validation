"""Generate Python schema models by introspecting the live database.

This module queries `information_schema` using your existing `get_db_connection()`
and writes a module with Pydantic models and TypedDicts.
"""
from typing import List, Dict, Tuple, Optional
import re
import textwrap
import logging
from datetime import datetime, date
import uuid
from decimal import Decimal

from utils.database import get_db_connection

logger = logging.getLogger(__name__)


def _snake_to_pascal(name: str) -> str:
    return ''.join(part.capitalize() for part in re.split(r'[^a-zA-Z0-9]', name))


def _map_sql_type_to_py(data_type: str, udt_name: str) -> str:
    """Map basic SQL data types to Python typing strings."""
    t = data_type.lower() if data_type else udt_name.lower()

    if t in ('uuid', 'uniqueidentifier') or udt_name.lower() == 'uuid':
        return 'uuid.UUID'
    if 'char' in t or 'text' in t or 'varchar' in t:
        return 'str'
    if t in ('integer', 'int4', 'smallint', 'bigint', 'int8') or 'int' in t:
        return 'int'
    if t in ('numeric', 'decimal', 'real', 'double precision') or 'numeric' in t:
        return 'Decimal'
    if t in ('boolean', 'bool'):
        return 'bool'
    if 'timestamp' in t or 'date' in t or t in ('timestamptz', 'timestamp without time zone', 'timestamp with time zone'):
        return 'datetime'
    if t in ('date',):
        return 'date'
    if 'json' in t:
        return 'dict'
    if t in ('bytea',):
        return 'bytes'
    # fallback
    return 'Any'


def get_tables(schema: str = 'public') -> List[Tuple[str, str]]:
    """Return list of (table_schema, table_name) for user tables."""
    q = (
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_type = 'BASE TABLE' AND table_schema = %s ORDER BY table_schema, table_name"
    )
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(q, (schema,))
            rows = cur.fetchall()
    return rows


def get_columns(table_name: str, schema: str = 'public') -> List[Dict]:
    """Return detailed column info for a table."""
    q = (
        "SELECT column_name, is_nullable, data_type, udt_name, column_default, character_maximum_length, numeric_precision "
        "FROM information_schema.columns WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position"
    )
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(q, (schema, table_name))
            rows = cur.fetchall()
    cols = []
    for r in rows:
        cols.append({
            'name': r[0],
            'is_nullable': (r[1] == 'YES'),
            'data_type': r[2],
            'udt_name': r[3],
            'column_default': r[4],
            'max_length': r[5],
            'numeric_precision': r[6]
        })
    return cols


def _render_typedict(table: str, cols: List[Dict]) -> str:
    class_name = _snake_to_pascal(table) + 'Row'
    lines = [f'class {class_name}(TypedDict, total=False):', f'    """TypedDict for {table} table"""']
    for c in cols:
        py_type = _map_sql_type_to_py(c['data_type'] or '', c['udt_name'] or '')
        type_str = py_type
        if c['is_nullable']:
            type_str = f'Optional[{type_str}]'
        lines.append(f'    {c["name"]}: {type_str}')
    return '\n'.join(lines)


def _render_pydantic_model(table: str, cols: List[Dict]) -> str:
    class_name = _snake_to_pascal(table) + 'Model'
    lines = [f'class {class_name}(BaseModel):', f'    """Pydantic model for `{table}` table."""']
    for c in cols:
        py_type = _map_sql_type_to_py(c['data_type'] or '', c['udt_name'] or '')
        type_str = py_type
        default = '...'
        if c['is_nullable']:
            type_str = f'Optional[{type_str}]'
            default = 'None'
        # fallback type Any requires import
        lines.append(f'    {c["name"]}: {type_str} = {default}')
    return '\n'.join(lines)


def generate_schemas_from_db(out_file: str = 'utils/db_schemas.py', schema: str = 'public', formats: List[str] = None) -> None:
    """Introspect DB and generate schema module.

    formats: list containing any of 'pydantic', 'typed'
    """
    if formats is None:
        formats = ['pydantic', 'typed']

    imports = set()
    body_parts = []

    tables = get_tables(schema)

    for table_schema, table_name in tables:
        cols = get_columns(table_name, table_schema)
        # Determine if special types used
        for c in cols:
            mapped = _map_sql_type_to_py(c['data_type'] or '', c['udt_name'] or '')
            if mapped in ('datetime',):
                imports.add('from datetime import datetime')
            if mapped == 'date':
                imports.add('from datetime import date')
            if mapped == 'uuid.UUID':
                imports.add('import uuid')
            if mapped == 'Decimal':
                imports.add('from decimal import Decimal')
            if mapped == 'Any':
                imports.add('from typing import Any')

        if 'typed' in formats:
            body_parts.append(_render_typedict(table_name, cols))
            body_parts.append('')
        if 'pydantic' in formats:
            body_parts.append(_render_pydantic_model(table_name, cols))
            body_parts.append('')

    header = [
        '"""Auto-generated DB schemas (introspected from live DB).',
        'Do not edit manually - regenerate with `scripts/generate_db_schemas.py`',
        '"""',
        '',
        'from typing import Optional, TypedDict',
        'from pydantic import BaseModel',
    ]

    # add imports
    header.extend(sorted(list(imports)))

    content = '\n'.join(header) + '\n\n' + '\n'.join(body_parts)

    with open(out_file, 'w', encoding='utf-8') as fh:
        fh.write(content)

    logger.info('Wrote schemas to %s', out_file)


if __name__ == '__main__':
    # Simple CLI support
    import argparse
    parser = argparse.ArgumentParser(description='Generate DB schemas from live DB')
    parser.add_argument('--out-file', default='utils/db_schemas.py')
    parser.add_argument('--schema', default='public')
    parser.add_argument('--formats', default='pydantic,typed')
    args = parser.parse_args()
    fmts = [s.strip() for s in args.formats.split(',') if s.strip()]
    generate_schemas_from_db(args.out_file, args.schema, fmts)
