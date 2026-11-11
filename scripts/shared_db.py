"""Ralph initializes one shared dev identity; all five members verify the same UUID."""
import argparse
import os
from pathlib import Path
from uuid import uuid4
from dotenv import load_dotenv
import psycopg


def main():
    load_dotenv(Path(__file__).resolve().parents[1]/'.env')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--initialize',action='store_true')
    args=parser.parse_args()
    url=os.getenv('SHARED_DATABASE_URL')
    if not url:
        raise SystemExit('Ralph must provide one SHARED_DATABASE_URL to all five members first.')
    try:
        with psycopg.connect(url,connect_timeout=10) as conn:
            if args.initialize:
                conn.execute('CREATE SCHEMA IF NOT EXISTS tutordesk_meta')
                conn.execute('''CREATE TABLE IF NOT EXISTS tutordesk_meta.dev_identity (
                    name TEXT PRIMARY KEY, id UUID NOT NULL)''')
                conn.execute("INSERT INTO tutordesk_meta.dev_identity(name,id) VALUES('shared-dev',%s) ON CONFLICT(name) DO NOTHING",(uuid4(),))
            result=conn.execute("SELECT id FROM tutordesk_meta.dev_identity WHERE name='shared-dev'").fetchone()
            if result is None:
                raise SystemExit('No shared-dev identity exists. Ralph must initialize it first.')
            print('Shared dev database ID: '+str(result[0]))
    except psycopg.Error:
        raise SystemExit('Could not verify the shared database. Check the URL, TLS settings, permissions and initialization with Ralph.') from None


if __name__=='__main__':
    main()
