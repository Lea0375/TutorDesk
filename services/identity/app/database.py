"""Database connections. If IDENTITY_DB_SCHEMA is set (e.g. "identity"), every
connection works only inside that schema, so Identity can share one PostgreSQL
server with other services while still owning its own tables (Render's free
plan allows one database)."""
import os
import re

import psycopg


def schema():
    name = os.environ.get('IDENTITY_DB_SCHEMA', '').strip()
    if name and not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', name):
        raise RuntimeError('IDENTITY_DB_SCHEMA must be lowercase letters, digits or _')
    return name


def connect(url, **kwargs):
    if schema():
        kwargs['options'] = f'-c search_path={schema()},pg_catalog'
    return psycopg.connect(url, **kwargs)

