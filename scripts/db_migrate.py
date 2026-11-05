"""Apply the team's SQL files atomically; preserve existing TD-3/8/9/10 SQL.

Usage: DATABASE_URL=... python scripts/db_migrate.py
For a database created before TD-1, explicitly record only migrations already
applied: --record-applied 001_init_schema.sql (repeat for each applied file).
"""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re

from dotenv import load_dotenv
import psycopg

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / 'Documents/tutordesk/db/migrations'
TD8_VERSIONS = {'002_td8_available_places.sql', '002_td8_availability.sql'}


def migration_plan(directory=MIGRATIONS, td8=None):
    files = sorted(directory.glob('[0-9]*.sql'))
    if not files:
        raise ValueError(f'No team SQL migrations found in {directory}. Add TD-3 first.')
    available = {p.name for p in files}
    selected = td8 or ('002_td8_available_places.sql' if '002_td8_available_places.sql' in available
                       else '002_td8_availability.sql')
    if td8 and selected not in available:
        raise ValueError('TD8_MIGRATION names a file not present in this branch.')
    if selected not in TD8_VERSIONS:
        raise ValueError('Choose one of the two supported TD-8 migration filenames.')
    plan = [p for p in files if p.name not in TD8_VERSIONS or p.name == selected]
    prefixes = [p.name.split('_', 1)[0] for p in plan]
    if len(prefixes) != len(set(prefixes)):
        raise ValueError('Duplicate migration numbers remain. Resolve them before migrating.')
    return plan


def transaction_body(source):
    # The supplied team migrations all have one top-level BEGIN/COMMIT pair.
    # Let psycopg own that pair so the schema change and receipt commit together.
    start = re.search(r'^BEGIN;[ \t]*$', source, flags=re.MULTILINE | re.IGNORECASE)
    end = re.search(r'^COMMIT;\s*$', source, flags=re.MULTILINE | re.IGNORECASE)
    if not start or not end or end.start() <= start.end() or source[end.end():].strip():
        raise ValueError('Expected a team SQL file wrapped in BEGIN; and final COMMIT;.')
    return source[:start.start()] + source[start.end():end.start()]


def migrate(url, directory=MIGRATIONS, td8=None, record_applied=()):
    plan = migration_plan(directory, td8)
    known = {p.name: p for p in plan}
    if set(record_applied) - set(known):
        raise ValueError('A recorded filename is not in the selected migration plan.')
    with psycopg.connect(url, autocommit=True, connect_timeout=10) as conn:
        # All teammates using this runner serialize schema changes on one session lock.
        conn.execute('SELECT pg_advisory_lock(430, 1)')
        try:
            conn.execute('CREATE SCHEMA IF NOT EXISTS tutordesk_meta')
            conn.execute('''CREATE TABLE IF NOT EXISTS tutordesk_meta.migrations (
                filename TEXT PRIMARY KEY, checksum TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now())''')
            applied = dict(conn.execute('SELECT filename,checksum FROM tutordesk_meta.migrations').fetchall())
            unknown = set(applied) - set(known)
            if unknown:
                raise ValueError('Database has migrations absent from this branch/TD-8 selection: '+', '.join(sorted(unknown)))
            has_schema = conn.execute("SELECT to_regclass('public.centers') IS NOT NULL").fetchone()[0]
            if has_schema and not applied and not record_applied:
                raise ValueError('Existing TD-3 database detected. Record the migrations already installed with --record-applied; nothing was replayed.')
            for path in plan:
                source = path.read_text(encoding='utf-8')
                checksum = sha256(source.encode()).hexdigest()
                if path.name in applied:
                    if applied[path.name] != checksum:
                        raise ValueError('Previously applied SQL has changed: '+path.name+'. Add a new migration instead.')
                    continue
                with conn.transaction():
                    if path.name not in record_applied:
                        conn.execute(transaction_body(source))
                    conn.execute('INSERT INTO tutordesk_meta.migrations(filename,checksum) VALUES(%s,%s)',
                                 (path.name,checksum))
                action = 'Recorded existing' if path.name in record_applied else 'Applied'
                print(action+' '+path.name)
        finally:
            conn.execute('SELECT pg_advisory_unlock(430, 1)')


def main():
    load_dotenv(ROOT / '.env')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record-applied', action='append', default=[])
    args = parser.parse_args()
    url = os.getenv('DATABASE_URL')
    if not url:
        raise SystemExit('Set DATABASE_URL before applying database migrations.')
    try:
        migrate(url, td8=os.getenv('TD8_MIGRATION'), record_applied=args.record_applied)
    except (ValueError, psycopg.Error) as exc:
        # Database exceptions can contain sensitive server details: do not print DSN or SQL.
        if isinstance(exc, ValueError):
            raise SystemExit(str(exc)) from None
        raise SystemExit('Database migration failed (SQLSTATE '+str(exc.sqlstate)+'). No partial migration was committed. Check the selected files and database permissions.') from None


if __name__ == '__main__':
    main()
