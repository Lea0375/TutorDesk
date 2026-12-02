"""Database connections. If ACADEMIC_DB_SCHEMA is set (e.g. "academic"), every
connection works only inside that schema, so Academic can share one PostgreSQL
server with other services while still owning its own tables (Render's free
plan allows one database)."""
import os
import re

import psycopg


def schema():
    name = os.environ.get('ACADEMIC_DB_SCHEMA', '').strip()
    if name and not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', name):
        raise RuntimeError('ACADEMIC_DB_SCHEMA must be lowercase letters, digits or _')
    return name


def connect(url, **kwargs):
    if schema():
        kwargs['options'] = f'-c search_path={schema()},pg_catalog'
    return psycopg.connect(url, **kwargs)

