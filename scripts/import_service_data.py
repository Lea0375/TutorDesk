"""Copy website-owned records into isolated Identity/Academic schemas.

Dry-run by default. Never changes source records or overwrites destination data.
Apply only during a verified write freeze, after taking a PostgreSQL backup.
"""
import argparse
import json
import os
from pathlib import Path
import re

import psycopg
from psycopg import sql

NAME = re.compile(r'^[a-z_][a-z0-9_]{0,62}$')
ACADEMIC = ('families', 'students', 'classes', 'class_occurrences', 'enrollments', 'attendance', 'makeups')
IDENTITY = ('centers', 'staff', 'staff_credentials', 'staff_sessions', 'family_directory',
            'family_accounts', 'family_sessions', 'owner_center_access', 'account_setup_links',
            'demo_setup_receipts')
KEYS = {'owner_center_access': ('owner_staff_id', 'target_staff_id'),
        'account_setup_links': ('token_hash',), 'demo_setup_receipts': ('center_id',)}


def mappings(source, academic, identity):
    result = []
    for table in IDENTITY:
        columns = sql.SQL('id,center_id,parent_name') if table == 'family_directory' else sql.SQL('*')
        origin = 'families' if table == 'family_directory' else table
        query = sql.SQL('SELECT {} FROM {}').format(columns, sql.Identifier(source, origin))
        result.append((identity, table, query))
    result.append((academic, 'center_settings', sql.SQL('SELECT * FROM {}').format(sql.Identifier(source, 'centers'))))
    result.extend((academic, t, sql.SQL('SELECT * FROM {}').format(sql.Identifier(source, t))) for t in ACADEMIC)
    return result


def inspect_table(conn, schema, table, query):
    target = sql.Identifier(schema, table)
    keys = KEYS.get(table, ('id',))
    join = sql.SQL(' AND ').join(sql.SQL('t.{}=s.{}').format(sql.Identifier(k), sql.Identifier(k)) for k in keys)
    key = sql.Identifier(keys[0])
    counts = conn.execute(sql.SQL('''WITH source AS ({}), converted AS (
        SELECT r.* FROM source s CROSS JOIN LATERAL jsonb_populate_record(NULL::{},to_jsonb(s)) r)
        SELECT (SELECT count(*) FROM converted), (SELECT count(*) FROM {}),
        (SELECT count(*) FROM converted s LEFT JOIN {} t ON {} WHERE t.{} IS NULL),
        (SELECT count(*) FROM {} t LEFT JOIN converted s ON {} WHERE s.{} IS NULL),
        (SELECT count(*) FROM converted s JOIN {} t ON {}
         WHERE (to_jsonb(t)-'updated_at') IS DISTINCT FROM (to_jsonb(s)-'updated_at'))''').format(
        query, target, target, target, join, key, target, join, key, target, join)).fetchone()
    return dict(table=schema+'.'+table, source=counts[0], target=counts[1], missing=counts[2],
                target_only=counts[3], conflicts=counts[4])


def import_data(url, source='public', academic='academic', identity='identity', apply=False,
                writes_paused=False, backup_confirmed=False):
    names = (source, academic, identity)
    if len(set(names)) != 3 or any(not NAME.fullmatch(n) for n in names) or 'public' in (academic, identity):
        raise ValueError('Choose distinct, validated source and target schemas; targets cannot be public')
    if apply and not (writes_paused and backup_confirmed):
        raise ValueError('Before applying, confirm a backup and pause website writes')
    plan = mappings(source, academic, identity)
    with psycopg.connect(url, connect_timeout=10) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        conn.execute("SET LOCAL lock_timeout = '10s'")
        conn.execute("SET LOCAL statement_timeout = '120s'")
        if apply:
            conn.execute('SELECT pg_advisory_xact_lock(430,3401)')
            sources = tuple(dict.fromkeys(('centers',)+tuple(t for t in IDENTITY if t != 'family_directory')+ACADEMIC))
            conn.execute(sql.SQL('LOCK TABLE {} IN SHARE MODE').format(
                sql.SQL(',').join(sql.Identifier(source, t) for t in sources)))
            conn.execute(sql.SQL('LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE').format(
                sql.SQL(',').join(sql.Identifier(s, t) for s, t, _ in plan)))
        unsafe = conn.execute(sql.SQL('''SELECT count(*) FROM {} a JOIN {} f
            ON f.id=a.family_id AND f.center_id=a.center_id WHERE a.is_active AND f.archived_at IS NOT NULL''')
            .format(sql.Identifier(source,'family_accounts'), sql.Identifier(source,'families'))).fetchone()[0]
        if unsafe:
            raise ValueError('Disable accounts of archived families before importing')
        receipt = conn.execute('SELECT to_regclass(%s)', (identity+'.website_import_receipt',)).fetchone()[0]
        results = [inspect_table(conn, *entry) for entry in plan]
        if any(r['target_only'] or r['conflicts'] for r in results):
            raise ValueError('Destination data differs from the source; refusing to overwrite or merge it')
        if receipt and any(r['missing'] for r in results):
            raise ValueError('An import was already applied and data changed; reconcile before repeating')
        if apply and not receipt:
            for schema, table, query in plan:
                # Trigger bodies use unqualified names: bind every insert to its
                # destination schema so capacity/auth triggers cannot touch public.
                conn.execute(sql.SQL('SET LOCAL search_path TO {},pg_catalog').format(sql.Identifier(schema)))
                target = sql.Identifier(schema, table)
                keys = sql.SQL(',').join(sql.Identifier(k) for k in KEYS.get(table, ('id',)))
                conn.execute(sql.SQL('''INSERT INTO {} SELECT r.* FROM ({}) s CROSS JOIN LATERAL
                    jsonb_populate_record(NULL::{},to_jsonb(s)) r ON CONFLICT ({}) DO NOTHING''')
                    .format(target, query, target, keys))
            results = [inspect_table(conn, *entry) for entry in plan]
            if any(r['missing'] or r['conflicts'] or r['target_only'] for r in results):
                raise ValueError('Post-import verification failed; the entire transaction was rolled back')
            conn.execute(sql.SQL('''CREATE TABLE {} (
                source_schema text PRIMARY KEY, imported_at timestamptz NOT NULL DEFAULT now())''')
                .format(sql.Identifier(identity,'website_import_receipt')))
            conn.execute(sql.SQL('INSERT INTO {}(source_schema) VALUES(%s)').format(
                sql.Identifier(identity,'website_import_receipt')), (source,))
        return {'mode':'apply' if apply else 'dry-run', 'already_imported':bool(receipt), 'tables':results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--writes-paused', action='store_true')
    parser.add_argument('--backup-confirmed', action='store_true')
    parser.add_argument('--backup-file')
    parser.add_argument('--source-schema', default='public')
    parser.add_argument('--academic-schema', default='academic')
    parser.add_argument('--identity-schema', default='identity')
    args = parser.parse_args()
    url = os.environ.get('DATABASE_URL','')
    if not url:
        parser.error('Set DATABASE_URL privately; never pass credentials on the command line')
    if args.apply:
        try:
            with Path(args.backup_file or '').open('rb') as backup:
                valid = backup.read(5) == b'PGDMP'
        except OSError:
            valid = False
        if not valid:
            parser.error('--backup-file must name an existing pg_dump custom-format backup')
    try:
        result = import_data(url, args.source_schema, args.academic_schema, args.identity_schema,
                             args.apply, args.writes_paused, args.backup_confirmed)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    except psycopg.Error:
        raise SystemExit('Import failed and rolled back. Check migrations, constraints and connectivity; credentials are not printed.') from None
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
