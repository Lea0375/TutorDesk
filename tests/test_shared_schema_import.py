"""Real PostgreSQL import checks, gated by an explicitly disposable CI database."""
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from scripts.db_migrate import migrate
from scripts.seed_reference import seed_main
from scripts.import_service_data import import_data

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def database():
    url=os.environ.get('SHARED_SCHEMA_TEST_URL')
    if not url:pytest.skip('Disposable SHARED_SCHEMA_TEST_URL is not configured')
    # CI creates this empty database. Never drop or reset the source schema.
    subprocess.run([sys.executable,'scripts/db_migrate.py'],cwd=ROOT,env=dict(os.environ,DATABASE_URL=url),check=True)
    seed_main(url,'CI-only-schema-test-password!')
    return url


@pytest.fixture
def targets(database):
    suffix=uuid4().hex[:10];academic='academic_'+suffix;identity='identity_'+suffix
    for service,schema in (('academic',academic),('identity',identity)):
        subprocess.run([sys.executable,'scripts/migrate.py'],cwd=ROOT/'services'/service,
            env=dict(os.environ,DATABASE_URL=database,**{service.upper()+'_DB_SCHEMA':schema}),check=True)
    yield database,academic,identity
    with psycopg.connect(database) as conn:
        for name in (academic,identity):conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(name)))


def test_dry_run_import_preserves_accounts_ids_and_relationships(targets):
    url,academic,identity=targets
    result=import_data(url,academic=academic,identity=identity)
    assert result['mode']=='dry-run' and all(t['target']==0 for t in result['tables'])
    assert sum(t['source'] for t in result['tables'])>500
    with psycopg.connect(url) as conn:
        assert conn.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier(identity,'staff'))).fetchone()[0]==0
    with psycopg.connect(url) as conn:
        before=conn.execute("SELECT jsonb_agg(to_jsonb(c) ORDER BY id) FROM public.classes c").fetchone()[0]
    import_data(url,academic=academic,identity=identity,apply=True,writes_paused=True,backup_confirmed=True)
    with psycopg.connect(url) as conn:
        assert before==conn.execute("SELECT jsonb_agg(to_jsonb(c) ORDER BY id) FROM public.classes c").fetchone()[0]
    checked=import_data(url,academic=academic,identity=identity)
    assert all(t['source']==t['target'] and t['missing']==t['conflicts']==t['target_only']==0 for t in checked['tables'])
    with psycopg.connect(url) as conn:
        assert conn.execute(sql.SQL('''SELECT count(*) FROM {} t JOIN public.staff_credentials s ON s.id=t.id
            WHERE t.password_hash<>s.password_hash OR t.login_name<>s.login_name''').format(
                sql.Identifier(identity,'staff_credentials'))).fetchone()[0]==0
        assert conn.execute(sql.SQL('''SELECT count(*) FROM {} t JOIN public.family_accounts s ON s.id=t.id
            WHERE t.password_hash<>s.password_hash OR t.auth_version<>s.auth_version''').format(
                sql.Identifier(identity,'family_accounts'))).fetchone()[0]==0
    again=import_data(url,academic=academic,identity=identity,apply=True,writes_paused=True,backup_confirmed=True)
    assert again['already_imported']
    # Each API process can use its own schema without relying on public tables.
    for service,schema,table in (('academic',academic,'families'),('identity',identity,'staff_credentials')):
        command="from app.database import connect; import os; c=connect(os.environ['DATABASE_URL']); assert c.execute('SELECT count(*) FROM "+table+"').fetchone()[0]>0"
        subprocess.run([sys.executable,'-c',command],cwd=ROOT/'services'/service,
            env=dict(os.environ,DATABASE_URL=url,**{service.upper()+'_DB_SCHEMA':schema}),check=True)


def test_conflicting_destination_rolls_back_without_overwriting(targets):
    url,academic,identity=targets
    import_data(url,academic=academic,identity=identity,apply=True,writes_paused=True,backup_confirmed=True)
    with psycopg.connect(url) as conn:
        conn.execute(sql.SQL("UPDATE {} SET full_name='Changed in Identity'").format(sql.Identifier(identity,'staff')))
    with pytest.raises(ValueError,match='differs'):
        import_data(url,academic=academic,identity=identity,apply=True,writes_paused=True,backup_confirmed=True)
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM public.staff WHERE full_name='Changed in Identity'").fetchone()[0]==0


def test_apply_requires_backup_and_write_pause(targets):
    url,academic,identity=targets
    with pytest.raises(ValueError,match='backup'):
        import_data(url,academic=academic,identity=identity,apply=True)
    with pytest.raises(ValueError,match='distinct'):
        import_data(url,source='public',academic='public',identity=identity)


def test_new_account_metadata_and_sessions_are_preserved(targets):
    from hashlib import sha256
    import secrets
    from scripts.seed_reference import CENTERS, identity as record_id
    from tutordesk_app.account_store import AccountStore
    from tutordesk_app.auth_store import StaffRepository
    url,academic,identity=targets
    repo=StaffRepository(url)
    user=repo.credential('jounieh.staff1@demo.tutordesk.test')
    token=secrets.token_urlsafe(32)
    assert repo.start_session(user,token)
    actor=repo.resolve(token)
    setup=AccountStore(url).issue_setup(actor,'staff',record_id(CENTERS[0],'staff',1),'jounieh.staff2@demo.tutordesk.test')
    with psycopg.connect(url) as conn:
        conn.execute('INSERT INTO public.demo_setup_receipts(center_id) VALUES(%s) ON CONFLICT DO NOTHING',(CENTERS[0],))
    import_data(url,academic=academic,identity=identity,apply=True,writes_paused=True,backup_confirmed=True)
    with psycopg.connect(url) as conn:
        for table in ('owner_center_access','account_setup_links','demo_setup_receipts','staff_sessions'):
            count=conn.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier(identity,table))).fetchone()[0]
            assert count>0
        assert conn.execute(sql.SQL('SELECT token_hash FROM {} WHERE token_hash=%s').format(
            sql.Identifier(identity,'account_setup_links')),(sha256(setup.encode()).hexdigest(),)).fetchone()
    # API login resolves copied credentials; Academic reads only its schema.
    command = '''
import os,time,jwt
from app import create_app
app=create_app()
token=jwt.encode({'sub':'website','aud':'identity','iss':'tutordesk-web','exp':int(time.time())+60},os.environ['TUTORDESK_JWT_SECRET'],algorithm='HS256')
r=app.test_client().post('/v1/staff/login',json={'username':'jounieh.staff1@demo.tutordesk.test','password':'CI-only-schema-test-password!'},headers={'Authorization':'Bearer '+token})
assert r.status_code==200 and r.json['result']
r=app.test_client().post('/v1/staff/resolve',json={'token':r.json['result']},headers={'Authorization':'Bearer '+token})
assert r.status_code==200 and r.json['result']
'''
    subprocess.run([sys.executable,'-c',command],cwd=ROOT/'services'/'identity',env=dict(os.environ,
        DATABASE_URL=url,IDENTITY_DB_SCHEMA=identity,TUTORDESK_JWT_SECRET='ci-only-import-secret-with-32-characters!'),check=True)


def test_failed_constraints_roll_back_all_destination_tables(targets):
    url,academic,identity=targets
    # A synthetic destination-only rule models a later insert failing after accounts copied.
    with psycopg.connect(url) as conn:
        conn.execute(sql.SQL('ALTER TABLE {} ADD CONSTRAINT reject_import CHECK (false)').format(sql.Identifier(academic,'students')))
    with pytest.raises(psycopg.IntegrityError):
        import_data(url,academic=academic,identity=identity,apply=True,writes_paused=True,backup_confirmed=True)
    with psycopg.connect(url) as conn:
        assert conn.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier(identity,'staff'))).fetchone()[0]==0
        assert conn.execute('SELECT to_regclass(%s)',(identity+'.website_import_receipt',)).fetchone()[0] is None
