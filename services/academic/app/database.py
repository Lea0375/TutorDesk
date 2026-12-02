"""Academic connections. Optional schema isolation has no public-table fallback.

The supplied demo uses an independent database for every service.
"""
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

