"""CLI wrapper for generating DB schemas from live DB."""
import os
import sys
# ensure repo root on path so `utils` package is importable when run from scripts/
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import argparse
from utils.db_schema_generator import generate_schemas_from_db

parser = argparse.ArgumentParser(description='Generate DB schemas (Pydantic, TypedDict) from live DB')
parser.add_argument('--out-file', default='utils/db_schemas.py')
parser.add_argument('--schema', default='public')
parser.add_argument('--formats', default='pydantic,typed', help='Comma-separated list: pydantic,typed')

if __name__ == '__main__':
    args = parser.parse_args()
    fmts = [s.strip() for s in args.formats.split(',') if s.strip()]
    generate_schemas_from_db(args.out_file, args.schema, fmts)
