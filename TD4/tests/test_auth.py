from copy import deepcopy
import secrets
from uuid import uuid4
import pytest
from werkzeug.security import generate_password_hash
from tutordesk_app import create_app

PASSWORD='Test password 123!'
HASH=generate_password_hash(PASSWORD)


class MemoryStaff:
    """HTTP behavior test double; PostgreSQL integration is tested separately."""
    def __init__(self):
        self.center=uuid4()
        self.owner=self.add('owner','owner_manager')
        self.attendance=self.add('attendance','attendance_staff')
        self.billing=self.add('billing','billing_staff')
        self.disabled=self.add('disabled','attendance_staff',active=False)
        self.unassigned=self.add('unassigned',None)
        self.tokens={}
        self.creations=[]

    def add(self,name,role,active=True,center=None):
        if not hasattr(self,'users'):self.users={}
        user=dict(id=uuid4(),center_id=center or self.center,full_name=name.title(),email=name+'@test.example',
                  center_name='Center A',login_name=name,password_hash=HASH,access_role=role,auth_version=1,is_active=active)
        self.users[name]=user
        return user

    def credential(self,name):
        return deepcopy(self.users.get(name))

    def start_session(self,user,token):
        current=self.users[user['login_name']]
        if current['auth_version']!=user['auth_version']:return False
        self.tokens[token]=(current['login_name'],current['auth_version'])
        return True

    def resolve(self,token):
        item=self.tokens.get(token)
        if not item:return None
        user=self.users[item[0]]
        if not user['is_active'] or item[1]!=user['auth_version']:return None
        return deepcopy(user)

    def revoke(self,token):self.tokens.pop(token,None)

    def list_staff(self,center):
        return [deepcopy(u) for u in self.users.values() if u['center_id']==center]

    def create_staff(self,actor,details):
        self.creations.append(details)
        user=self.add(details['username'],details['access_role'])
        user.update(full_name=details['full_name'],email=details['email'],password_hash=details['password_hash'])
        return user['id']

    def assign_role(self,actor,target,role):
        user=next((u for u in self.users.values() if u['id']==target and u['center_id']==actor['center_id']),None)
        if user is None:raise LookupError
        owners=sum(u['access_role']=='owner_manager' and u['is_active'] and u['center_id']==actor['center_id'] for u in self.users.values())
        if user['access_role']=='owner_manager' and role!='owner_manager' and owners<=1:
            raise ValueError('Keep at least one active Owner/Manager for this center.')
        if user['access_role']!=role:user['auth_version']+=1
        user['access_role']=role


@pytest.fixture
def setup():
    repo=MemoryStaff()
    app=create_app({'TESTING':True,'SECRET_KEY':'test-cookie-key','AUTH_REPOSITORY':repo})
    return app,repo


def csrf(client,path='/login'):
    client.get(path)
    with client.session_transaction() as session:
        return session['csrf']


def signin(client,username,password=PASSWORD):
    return client.post('/login',data={'csrf':csrf(client),'username':username,'password':password})


def test_valid_credentials_open_assigned_workspace(setup):
    app,repo=setup; client=app.test_client()
    assert signin(client,' OWNER ').status_code==302
    page=client.get('/workspace')
    assert page.status_code==200 and b'Center A' in page.data and b'Owner/Manager' in page.data
    assert page.headers['Cache-Control']=='no-store'


@pytest.mark.parametrize('name,password', [('unknown',PASSWORD),('owner','wrong'),('disabled',PASSWORD),('unassigned',PASSWORD)])
def test_all_invalid_credentials_have_generic_failure_and_no_workspace(setup,name,password):
    app,_=setup;client=app.test_client()
    response=signin(client,name,password)
    assert response.status_code==401
    assert b'Sign-in failed. Check your credentials and try again.' in response.data
    assert b'does not exist' not in response.data and b'disabled' not in response.data
    assert client.get('/workspace').status_code==302


def test_attendance_and_billing_cannot_assign_roles(setup):
    app,repo=setup
    for name in ('attendance','billing'):
        client=app.test_client();signin(client,name)
        assert client.get('/staff').status_code==403
        with client.session_transaction() as s: token=s.get('csrf')
        # Obtain a valid CSRF value through the workspace if needed.
        client.get('/workspace')
        with client.session_transaction() as s:token=s['csrf']
        assert client.post('/staff',data={'csrf':token,'action':'assign','staff_id':str(repo.owner['id']),
             'center_id':str(repo.center),'access_role':'billing_staff'}).status_code==403


def test_saved_role_is_used_on_next_signin_and_old_session_is_invalid(setup):
    app,repo=setup
    owner=app.test_client();staff=app.test_client()
    signin(owner,'owner');signin(staff,'attendance')
    response=owner.post('/staff',data={'csrf':csrf(owner,'/staff'),'action':'assign',
        'staff_id':str(repo.attendance['id']),'center_id':str(repo.center),'access_role':'billing_staff'})
    assert response.status_code==302
    assert repo.attendance['access_role']=='billing_staff'
    assert staff.get('/workspace').status_code==302
    signin(staff,'attendance')
    assert b'Billing staff' in staff.get('/workspace').data


def test_owner_can_create_account_assigned_to_own_center(setup):
    app,repo=setup;client=app.test_client();signin(client,'owner')
    response=client.post('/staff',data={'csrf':csrf(client,'/staff'),'action':'create','center_id':str(repo.center),
        'access_role':'billing_staff','full_name':'New Staff','email':'new@example.test','username':'new.staff','password':PASSWORD})
    assert response.status_code==302
    assert repo.creations[0]['password_hash'].startswith('scrypt:')
    assert repo.creations[0]['password_hash']!=PASSWORD
    other=app.test_client();assert signin(other,'new.staff').status_code==302
    assert b'Billing staff' in other.get('/workspace').data


def test_csrf_and_forged_center_are_rejected(setup):
    app,repo=setup;client=app.test_client()
    assert client.post('/login',data={'username':'owner','password':PASSWORD}).status_code==403
    signin(client,'owner')
    assert client.post('/staff',data={'csrf':csrf(client,'/staff'),'action':'assign','center_id':str(uuid4()),
        'staff_id':str(repo.attendance['id']),'access_role':'owner_manager'}).status_code==403


def test_other_center_staff_cannot_be_changed(setup):
    app,repo=setup;outsider=repo.add('other','attendance_staff',center=uuid4())
    client=app.test_client();signin(client,'owner')
    assert b'other@test.example' not in client.get('/staff').data
    response=client.post('/staff',data={'csrf':csrf(client,'/staff'),'action':'assign',
        'center_id':str(repo.center),'staff_id':str(outsider['id']),'access_role':'owner_manager'})
    assert response.status_code==404 and outsider['access_role']=='attendance_staff'


def test_last_administrator_cannot_be_demoted(setup):
    app,repo=setup;client=app.test_client();signin(client,'owner')
    response=client.post('/staff',data={'csrf':csrf(client,'/staff'),'action':'assign','center_id':str(repo.center),
        'staff_id':str(repo.owner['id']),'access_role':'attendance_staff'})
    assert response.status_code==422 and repo.owner['access_role']=='owner_manager'


def test_logout_revokes_server_session(setup):
    app,repo=setup;client=app.test_client();signin(client,'owner')
    token=csrf(client,'/workspace')
    assert client.post('/logout',data={'csrf':token}).status_code==302
    assert not repo.tokens and client.get('/workspace').status_code==302


def test_auth_routes_need_a_configured_secret():
    app=create_app({'SECRET_KEY':None,'AUTH_REPOSITORY':MemoryStaff()})
    assert app.test_client().get('/login').status_code==503
    assert app.test_client().get('/health/live').status_code==200


def test_owner_bootstrap_command_uses_app_context_and_hidden_password_prompt(setup,monkeypatch):
    app,repo=setup
    saved=[]
    def bootstrap(name,email,username,password_hash,**kwargs):
        saved.append((name,email,username,password_hash,kwargs))
        return uuid4(),repo.center
    monkeypatch.setattr(repo,'bootstrap_owner',bootstrap,raising=False)
    result=app.test_cli_runner().invoke(args=['create-owner','--name','New Owner','--email','new@example.test',
        '--username','new.owner','--center-name','Center A'],input=PASSWORD+'\n'+PASSWORD+'\n')
    assert result.exit_code==0,result.output
    assert 'Owner created' in result.output and PASSWORD not in result.output
    assert saved[0][3].startswith('scrypt:')


def test_cookie_role_and_center_claims_do_not_grant_access(setup):
    app,_=setup;client=app.test_client();signin(client,'attendance')
    with client.session_transaction() as s:
        s['access_role']='owner_manager';s['center_id']=str(uuid4())
    assert client.get('/staff').status_code==403


def test_non_ascii_invalid_csrf_is_rejected(setup):
    app,_=setup;client=app.test_client();client.get('/login')
    assert client.post('/login',data={'csrf':'é','username':'owner','password':PASSWORD}).status_code==403


def test_replaying_logged_out_cookie_does_not_restore_access(setup):
    app,_=setup;client=app.test_client();signin(client,'owner')
    token=csrf(client,'/workspace')
    old_cookie=client.get_cookie('tutordesk_session').value
    client.post('/logout',data={'csrf':token})
    client.set_cookie('tutordesk_session',old_cookie)
    assert client.get('/workspace').status_code==302


def test_unusable_stored_hash_still_has_generic_failure(setup):
    app,repo=setup;repo.owner['password_hash']='scrypt:broken'
    response=signin(app.test_client(),'owner')
    assert response.status_code==401
    assert b'Sign-in failed. Check your credentials and try again.' in response.data
