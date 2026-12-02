"""TD-23/30/38 integration evidence against dedicated disposable PostgreSQL databases.

CI supplies SPRINT_DATABASE_URL and SPRINT_BILLING_DATABASE_URL. Never use a team
or production DB: the reference seeder requires empty/reference-only databases.
"""
from datetime import date
import os
from uuid import uuid4
import pytest
import psycopg
from werkzeug.security import generate_password_hash
from scripts.db_migrate import migrate
from scripts.seed_reference import CENTERS, identity, reference_counts, seed_main, seed_billing
from tutordesk_app import create_app
from tutordesk_app.family_auth import FamilyAuthRepository
from test_auth import csrf, signin

PASSWORD='Integration-only-password-430!'
pytestmark=pytest.mark.skipif(not os.getenv('SPRINT_DATABASE_URL'),reason='Requires dedicated sprint PostgreSQL databases.')


@pytest.fixture(scope='module')
def reference():
    url=os.environ['SPRINT_DATABASE_URL']
    migrate(url)
    seed_main(url,PASSWORD,date(2026,12,2))
    return url,create_app(dict(TESTING=True,DATABASE_URL=url))


def test_reference_counts_and_repeat_do_not_duplicate_or_reset_passwords(reference):
    url,app=reference
    assert reference_counts(url)==dict(students=500,classes=50,staff=10,billing_months=12)
    repository=FamilyAuthRepository(url)
    before=repository.credential('jounieh.family1@demo.tutordesk.test')['password_hash']
    seed_main(url,'Another-demo-password-430!',date(2026,12,2))
    assert reference_counts(url)==dict(students=500,classes=50,staff=10,billing_months=12)
    assert repository.credential('jounieh.family1@demo.tutordesk.test')['password_hash']==before
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT count(*) FROM students WHERE center_id=%s',(CENTERS[1],)).fetchone()[0]==10


def test_database_family_identity_revocation_and_cross_family_access(reference):
    url,app=reference;client=app.test_client()
    assert client.post('/family/login',data=dict(csrf=csrf(client,'/family/login'),username='jounieh.family1@demo.tutordesk.test',password=PASSWORD)).status_code==302
    assert client.get('/family/').status_code==200
    for center,n in ((CENTERS[0],4),(CENTERS[1],0)):
        sid=identity(center,'student',n);eid=identity(center,'enrollment',n)
        assert client.get(f'/family/children/{sid}').status_code==404
        assert client.get(f'/family/enrollments/{eid}').status_code==404
    assert client.get('/billing').status_code==403
    with client.session_transaction() as s:old=s['family_token']
    repo=FamilyAuthRepository(url)
    with repo.connect() as conn:
        conn.execute('UPDATE family_accounts SET password_hash=%s WHERE login_name=%s',
                     (generate_password_hash(PASSWORD),'jounieh.family1@demo.tutordesk.test'))
    assert repo.resolve(old) is None and client.get('/family/').status_code==302
    assert client.post('/family/login',data=dict(csrf=csrf(client,'/family/login'),username='jounieh.family1@demo.tutordesk.test',password=PASSWORD)).status_code==302
    client.post('/family/logout',data={'csrf':csrf(client,'/family/')})
    assert client.get('/family/').status_code==302


def test_center_lists_search_direct_statement_export_and_writes_are_isolated(reference):
    url,app=reference;client=app.test_client();assert signin(client,'jounieh.staff1@demo.tutordesk.test',PASSWORD).status_code==302
    foreign=identity(CENTERS[1],'family',0)
    for path in ('/api/families','/api/students','/families'):
        response=client.get(path)
        assert response.status_code==200 and str(foreign).encode() not in response.data
        assert b'Beirut Study House' not in response.data
    for path in (f'/api/families/{foreign}',f'/families/{foreign}',f'/billing/families/{foreign}',
                 f'/families/{foreign}/statement?print=1',f'/families/{foreign}/notices',f'/families/{foreign}/account'):
        response=client.get(path)
        missing=uuid4()
        unknown=client.get(path.replace(str(foreign),str(missing)))
        assert response.status_code==unknown.status_code==404,(path,response.status_code)
        assert response.data.replace(str(foreign).encode(),b'[requested-id]')==unknown.data.replace(str(missing).encode(),b'[requested-id]')
    assert client.patch(f'/api/families/{foreign}',json={'parent_name':'Tampered'},headers={'X-CSRF-Token':csrf(client,'/workspace')}).status_code==404
    assert client.get('/api/search?resource=families&q=beirut.family').json=={'items':[]}
    found=client.get('/api/search?resource=families&q=jounieh.family1@').json['items']
    assert len(found)==1 and found[0]['id']==str(identity(CENTERS[0],'family',0))
    assert client.get('/api/families?center_id='+str(CENTERS[1])).status_code==400
    assert client.get('/families/'+str(identity(CENTERS[0],'family',0))).status_code==200
    assert client.get('/classes').status_code==200
    assert client.get('/enrollment').status_code==200


def test_billing_reference_and_cross_center_api(reference):
    billing=os.getenv('SPRINT_BILLING_DATABASE_URL')
    if not billing:pytest.skip('Requires separate Billing database.')
    import importlib.util
    from pathlib import Path
    import sys
    root=Path(__file__).resolve().parents[1]/'services/billing'
    sys.path.insert(0,str(root))
    spec=importlib.util.spec_from_file_location('billing_migrate_reference',root/'scripts/migrate.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);module.migrate(billing)
    seed_billing(billing,date(2026,12,2));seed_billing(billing,date(2026,12,2))
    with psycopg.connect(billing) as conn:
        assert conn.execute('SELECT count(*) FROM billing_enrollments WHERE center_id=%s',(CENTERS[0],)).fetchone()[0]==500
        assert conn.execute('SELECT count(*) FROM installments WHERE center_id=%s',(CENTERS[0],)).fetchone()[0]==6000
    from app import create_app as billing_app
    import jwt,time
    service=billing_app(database_url=billing,jwt_secret='sprint-only-secret-that-is-at-least-32-characters')
    caller=service.test_client()
    token=jwt.encode(dict(sub=str(uuid4()),center_id=str(CENTERS[0]),role='manager',exp=int(time.time())+60),service.config['JWT_SECRET'],algorithm='HS256')
    # The statement API is also the data source for printable exports.
    foreign=identity(CENTERS[1],'family',0)
    own=identity(CENTERS[0],'family',0)
    for suffix in ('balance','statement?from=2026-01-01&to=2026-12-31'):
        response=caller.get(f'/families/{foreign}/{suffix}',headers={'Authorization':'Bearer '+token})
        unknown=caller.get(f'/families/{uuid4()}/{suffix}',headers={'Authorization':'Bearer '+token})
        assert response.status_code==unknown.status_code==200
        foreign_data=response.json;unknown_data=unknown.json
        foreign_data.pop('family_id',None);unknown_data.pop('family_id',None)
        assert foreign_data==unknown_data  # Existing Billing contract: empty, non-disclosing response.
    assert caller.get(f'/families/{own}/balance',headers={'Authorization':'Bearer '+token}).status_code==200


def test_owner_can_provision_real_family_account_and_revoke_previous_sessions(reference):
    url,app=reference;owner=app.test_client();parent=app.test_client()
    assert signin(owner,'jounieh.staff1@demo.tutordesk.test',PASSWORD).status_code==302
    assert parent.post('/family/login',data=dict(csrf=csrf(parent,'/family/login'),username='jounieh.family1@demo.tutordesk.test',password=PASSWORD)).status_code==302
    with parent.session_transaction() as session:old=session['family_token']
    fid=identity(CENTERS[0],'family',0);path=f'/families/{fid}/account'
    assert owner.post(path,data=dict(csrf=csrf(owner,path),username='jounieh.family1@demo.tutordesk.test',password=PASSWORD)).status_code==302
    assert FamilyAuthRepository(url).resolve(old) is None
    foreign=identity(CENTERS[1],'family',0)
    assert owner.post(f'/families/{foreign}/account',data=dict(csrf=csrf(owner,'/workspace'),username='forged.parent',password=PASSWORD)).status_code==404
    signin(owner,'jounieh.staff2@demo.tutordesk.test',PASSWORD)
    assert owner.post(path,data=dict(csrf=csrf(owner,'/workspace'),username='forged.parent',password=PASSWORD)).status_code==403
