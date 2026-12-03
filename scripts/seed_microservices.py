"""One-time import into dedicated demo service databases. Existing rows are preserved.

Explicit operator-only setup command; never run during a web request or pod startup.
Only the deterministic fictional reference centers are accepted.
"""
import argparse
import os
from pathlib import Path
import sys

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.seed_reference import CENTERS,seed_main,seed_billing


def transfer(source,target,tables,center_table):
    if source==target:raise ValueError('Each service needs a distinct demo database')
    with psycopg.connect(source,row_factory=dict_row) as src, psycopg.connect(target) as dst:
        if src.execute('SELECT 1 FROM centers WHERE id NOT IN (%s,%s) LIMIT 1',CENTERS).fetchone():
            raise ValueError('Only the fictional reference centers may be imported')
        if dst.execute(sql.SQL('SELECT 1 FROM {} WHERE id NOT IN (%s,%s) LIMIT 1').format(sql.Identifier(center_table)),CENTERS).fetchone():
            raise ValueError('The target contains non-demo records')
        for origin,destination in tables:
            for row in src.execute(sql.SQL('SELECT * FROM {}').format(sql.Identifier(origin))).fetchall():
                fields=list(row)
                query=sql.SQL('INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING').format(
                    sql.Identifier(destination),sql.SQL(',').join(map(sql.Identifier,fields)),
                    sql.SQL(',').join(sql.Placeholder() for _ in fields))
                dst.execute(query,[row[f] for f in fields])


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--allow-demo-seed',action='store_true',required=True)
    parser.parse_args()
    source=os.environ['DATABASE_URL']
    # Existing seed validates the dedicated database and preserves reset passwords/payments.
    password=os.environ['TUTORDESK_DEMO_PASSWORD']
    if not 12<=len(password)<=256:raise ValueError('A demo password of 12–256 characters is required')
    urls=[source]+[os.environ[k] for k in ('BILLING_DATABASE_URL','ACADEMIC_DATABASE_URL','IDENTITY_DATABASE_URL')]
    if len(set(urls))!=len(urls):raise ValueError('Use separate demo databases')
    seed_main(source,password)
    seed_billing(os.environ['BILLING_DATABASE_URL'])
    transfer(source,os.environ['ACADEMIC_DATABASE_URL'],
        [('centers','center_settings')]+[(t,t) for t in ('families','students','classes','class_occurrences','enrollments','attendance','makeups')],
        'center_settings')
    transfer(source,os.environ['IDENTITY_DATABASE_URL'],
        [(t,t) for t in ('centers','staff','staff_credentials','owner_center_access')],'centers')
    with psycopg.connect(source,row_factory=dict_row) as src,psycopg.connect(os.environ['IDENTITY_DATABASE_URL']) as dst:
        for row in src.execute('SELECT id,center_id,parent_name FROM families'):
            dst.execute('INSERT INTO family_directory(id,center_id,parent_name) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',
                        (row['id'],row['center_id'],row['parent_name']))
        for row in src.execute('SELECT * FROM family_accounts'):
            fields=list(row)
            dst.execute(sql.SQL('INSERT INTO family_accounts ({}) VALUES ({}) ON CONFLICT DO NOTHING').format(
                sql.SQL(',').join(map(sql.Identifier,fields)),sql.SQL(',').join(sql.Placeholder() for _ in fields)),
                [row[f] for f in fields])
    print('Demo import complete: Academic and Identity own their live records. No existing rows overwritten.')


if __name__=='__main__':main()
