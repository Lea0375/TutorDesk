"""Apply the Academic service's migrations in name order, each once.

A file already applied is skipped; one changed after it was applied is
refused (add a new numbered file instead of editing an old one).
"""
import hashlib
import os
from pathlib import Path
import sys

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.database import connect, schema  # noqa: E402

MIGRATIONS = Path(__file__).resolve().parents[1] / 'migrations'


def migrate(url, directory=MIGRATIONS):
    files = sorted(directory.glob('*.sql'))
    if schema():
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema()}"')
    with connect(url, autocommit=True) as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS schema_migrations (
                            filename TEXT PRIMARY KEY, checksum TEXT NOT NULL,
                            applied_at TIMESTAMPTZ NOT NULL DEFAULT now())''')
        conn.execute('SELECT pg_advisory_lock(424244)')   # two pods starting at once wait for each other
        try:
            done = dict(conn.execute('SELECT filename, checksum FROM schema_migrations').fetchall())
            for path in files:
                sql = path.read_text(encoding='utf-8')
                # Ignore Windows vs Linux line endings, so a Git checkout never looks like an edit
                checksum = hashlib.sha256(sql.replace('\r\n', '\n').encode()).hexdigest()
                if path.name in done:
                    if done[path.name] != checksum:
                        raise SystemExit(f'{path.name} changed after it was applied. Add a new migration instead.')
                    continue
                with conn.transaction():
                    conn.execute(sql)
                    conn.execute('INSERT INTO schema_migrations (filename, checksum) VALUES (%s, %s)',
                                 (path.name, checksum))
                print(f'Applied {path.name}', flush=True)
        finally:
            conn.execute('SELECT pg_advisory_unlock(424244)')


if __name__ == '__main__':
    url = os.environ.get('DATABASE_URL')
    if not url:
        sys.exit('Missing DATABASE_URL')
    migrate(url)

