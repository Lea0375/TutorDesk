"""Database connections. If DOCUMENTS_DB_SCHEMA is set (e.g. "documents"), every
connection works only inside that schema, so Documents can share one PostgreSQL
server with other services while still owning its own tables (Render's free
plan allows one database)."""
import os
import re

import psycopg


def schema():
    name = os.environ.get('DOCUMENTS_DB_SCHEMA', '').strip()
    if name and not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', name):
        raise RuntimeError('DOCUMENTS_DB_SCHEMA must be lowercase letters, digits or _')
    return name


def connect(url, **kwargs):
    if schema():
        kwargs['options'] = f'-c search_path={schema()},public'
    return psycopg.connect(url, **kwargs)
