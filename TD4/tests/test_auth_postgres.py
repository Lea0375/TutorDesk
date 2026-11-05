"""Real database checks. CI runs these after migration 005; no SQLite substitute."""
import os
from uuid import uuid4
import pytest
from werkzeug.security import generate_password_hash
from tutordesk_app import create_app
from tutordesk_app.auth_store import StaffRepository
from test_auth import PASSWORD, csrf, signin

pytestmark=pytest.mark.skipif(not os.getenv('DATABASE_URL'),reason='Requires real PostgreSQL with migration 005.')


@pytest.fixture
def database_setup():
    repo=StaffRepository(os.environ['DATABASE_URL'])
    username='owner.'+uuid4().hex
    owner_id,center=repo.bootstrap_owner('Owner','owner@example.test',username,generate_password_hash(PASSWORD),center_name='TD-4 Test Center')
    actor=dict(id=owner_id,center_id=center,auth_version=1)
    staff_username='staff.'+uuid4().hex
    target=repo.create_staff(actor,dict(full_name='Attendance Staff',email='staff@example.test',username=staff_username,
        password_hash=generate_password_hash(PASSWORD),access_role='attendance_staff'))
    app=create_app({'TESTING':True,'SECRET_KEY':'test-cookie-key','AUTH_REPOSITORY':repo})
    try:
        yield app,repo,username,staff_username,target,center,owner_id
    finally:
        with repo.connect() as conn:
            for table in ('staff_sessions','staff_credentials','staff'):
                conn.execute(f'DELETE FROM {table} WHERE center_id=%s',(center,))
            conn.execute('DELETE FROM centers WHERE id=%s',(center,))


def test_real_signin_and_persisted_role_on_next_signin(database_setup):
    app,repo,owner_name,staff_name,target,center,_=database_setup
    owner=app.test_client();staff=app.test_client()
    assert signin(owner,owner_name).status_code==302
    assert signin(staff,staff_name).status_code==302
    assert b'Attendance staff' in staff.get('/workspace').data
    response=owner.post('/staff',data={'csrf':csrf(owner,'/staff'),'action':'assign',
        'center_id':str(center),'staff_id':str(target),'access_role':'billing_staff'})
    assert response.status_code==302
    with repo.connect() as conn:
        row=conn.execute('SELECT access_role,auth_version FROM staff WHERE center_id=%s AND id=%s',(center,target)).fetchone()
        assert row['access_role']=='billing_staff' and row['auth_version']==2
    assert staff.get('/workspace').status_code==302
    assert signin(staff,staff_name).status_code==302
    assert b'Billing staff' in staff.get('/workspace').data


def test_real_invalid_credentials_and_logout(database_setup):
    app,repo,owner_name,_,_,center,_=database_setup
    client=app.test_client()
    for name,password in ((owner_name,'wrong'),('missing.'+uuid4().hex,PASSWORD)):
        response=signin(client,name,password)
        assert response.status_code==401
        assert b'Sign-in failed. Check your credentials and try again.' in response.data
        assert client.get('/workspace').status_code==302
    signin(client,owner_name)
    token=csrf(client,'/workspace')
    client.post('/logout',data={'csrf':token})
    with repo.connect() as conn:
        assert conn.execute('SELECT count(*) AS n FROM staff_sessions WHERE center_id=%s',(center,)).fetchone()['n']==0


def test_real_last_owner_protection(database_setup):
    _,repo,_,_,_,center,owner_id=database_setup
    with pytest.raises(ValueError,match='at least one'):
        repo.assign_role(dict(id=owner_id,center_id=center,auth_version=1),owner_id,'billing_staff')
    with repo.connect() as conn:
        assert conn.execute('SELECT access_role FROM staff WHERE center_id=%s AND id=%s',(center,owner_id)).fetchone()['access_role']=='owner_manager'


def test_expired_database_session_cannot_open_workspace(database_setup):
    app,repo,owner_name,_,_,center,_=database_setup
    client=app.test_client();signin(client,owner_name)
    with repo.connect() as conn:
        conn.execute("UPDATE staff_sessions SET created_at=now()-interval '9 hours',expires_at=now()-interval '1 hour' WHERE center_id=%s",(center,))
    assert client.get('/workspace').status_code==302
