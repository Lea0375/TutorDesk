import os
import pytest
import psycopg
from tutordesk_app import create_app

pytestmark=pytest.mark.skipif(not os.getenv('DATABASE_URL'),reason='Requires an isolated PostgreSQL test database.')


def test_real_app_readiness_and_migration_receipts():
    url=os.environ['DATABASE_URL']
    assert create_app({'TESTING':True,'DATABASE_URL':url}).test_client().get('/health/ready').status_code==200
    with psycopg.connect(url) as conn:
        rows=conn.execute('SELECT filename FROM tutordesk_meta.migrations ORDER BY filename').fetchall()
        assert rows and rows[0][0]=='001_init_schema.sql'
        assert conn.execute("SELECT to_regclass('public.classes') IS NOT NULL").fetchone()[0]
