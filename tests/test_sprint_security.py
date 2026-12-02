"""TD-22/30/38: HTTP authorization tests, including automatic endpoint coverage."""
from copy import deepcopy
from datetime import time
from uuid import UUID, uuid4
import pytest
from werkzeug.security import check_password_hash, generate_password_hash
from tutordesk_app import create_app
from tutordesk_app.permissions import BILLING, POLICY
from tutordesk_app.center_store import FINANCIAL
from test_auth import MemoryStaff, csrf, signin, PASSWORD
from test_family_portal import FakePortal


class FamilyAccounts:
    def __init__(self,portal):
        self.portal=portal;self.accounts={};self.tokens={};self.writes=[]
    def add(self,username,center,family,active=True):
        row=dict(id=uuid4(),center_id=center,family_id=family,login_name=username,
                 password_hash=generate_password_hash(PASSWORD),auth_version=1,is_active=active)
        self.accounts[username]=row
        return row
    def credential(self,name):return deepcopy(self.accounts.get(name))
    def start_session(self,user,token):
        row=self.accounts[user['login_name']]
        if row['auth_version']!=user['auth_version'] or not row['is_active']:return False
        self.tokens[token]=(row['login_name'],row['auth_version']);return True
    def resolve(self,token):
        info=self.tokens.get(token)
        if not info:return None
        row=self.accounts[info[0]]
        if not row['is_active'] or row['auth_version']!=info[1]:return None
        return dict(row,parent_name=self.portal.families[row['family_id']]['name'],center_name='Demo center')
    def revoke(self,token):self.tokens.pop(token,None)
    def family(self,center,identity):
        f=self.portal.families.get(identity)
        return dict(id=identity,parent_name=f['name']) if f and f['center']==center else None
    def provision(self,actor,identity,username,password_hash):
        if not self.family(actor['center_id'],identity):raise LookupError
        self.writes.append(dict(family_id=identity,username=username,password_hash=password_hash,center=actor['center_id']))


@pytest.fixture
def access():
    staff=MemoryStaff();portal=FakePortal();other=uuid4()
    mine=portal.family(staff.center,'Rana Demo',[('Lina',[('Math',1,time(16),time(17),'confirmed')])])
    sibling=portal.family(staff.center,'SECRET SAME CENTER',[('Hidden',[('Private class',2,time(9),time(10),'confirmed')])])
    foreign=portal.family(other,'SECRET OTHER CENTER',[('Foreign',[('Private B',3,time(9),time(10),'confirmed')])])
    auth=FamilyAccounts(portal);auth.add('parent@demo.test',staff.center,mine)
    auth.add('disabled',staff.center,mine,False)
    app=create_app(dict(TESTING=True,AUTH_REPOSITORY=staff,FAMILY_AUTH_REPOSITORY=auth,FAMILY_PORTAL_STORE_FACTORY=portal.factory))
    return app,staff,auth,portal,dict(mine=mine,sibling=sibling,foreign=foreign)


def family_signin(client,name='parent@demo.test',password=PASSWORD):
    return client.post('/family/login',data=dict(csrf=csrf(client,'/family/login'),username=name,password=password))


def url(rule,**values):
    from werkzeug.routing import Map
    # Build from the actual registered rule, supplying valid converter values.
    arguments={a:uuid4() for a in rule.arguments}
    arguments.update(values)
    return rule.build(arguments)[1]


def test_family_login_is_real_session_and_role_comes_from_account(access):
    app,staff,auth,portal,ids=access;client=app.test_client()
    response=client.post('/family/login',data=dict(csrf=csrf(client,'/family/login'),username='PARENT@DEMO.TEST',password=PASSWORD,
        center_id=str(uuid4()),family_id=str(ids['foreign']),role='owner_manager'))
    assert response.status_code==302 and response.location.endswith('/family/')
    with client.session_transaction() as session:
        assert 'family_token' in session and 'auth_token' not in session
    page=client.get('/family/')
    assert page.status_code==200 and b'Lina' in page.data
    assert b'SECRET' not in page.data and b'Hidden' not in page.data
    assert page.headers['Cache-Control']=='no-store'
    for student in portal.students:
        if student['family']!=ids['mine']:
            assert client.get('/family/children/'+str(student['id'])).status_code==404
    for row in portal.enrollments:
        if row['class_name']!='Math':
            response=client.get('/family/enrollments/'+str(row['id']))
            assert response.status_code==404 and b'Private' not in response.data


@pytest.mark.parametrize('name,password',[('unknown',PASSWORD),('parent@demo.test','wrong'),('disabled',PASSWORD)])
def test_invalid_family_credentials_are_generic(access,name,password):
    app,*_=access;client=app.test_client();response=family_signin(client,name,password)
    assert response.status_code==401 and b'Sign-in failed. Check your credentials and try again.' in response.data
    assert client.get('/family/').status_code==302


def test_family_csrf_logout_and_revocation(access):
    app,_,auth,_,_=access;client=app.test_client()
    assert client.post('/family/login',data={'username':'parent@demo.test','password':PASSWORD}).status_code==403
    family_signin(client)
    with client.session_transaction() as s:old=s['family_token']
    assert client.post('/family/logout').status_code==403
    assert client.post('/family/logout',data={'csrf':csrf(client,'/family/')}).status_code==302
    assert old not in auth.tokens and client.get('/family/').status_code==302
    with client.session_transaction() as s:s['family_token']=old
    assert client.get('/family/').status_code==302


def test_authentication_switch_revokes_previous_identity(access):
    app,staff,auth,_,_=access;client=app.test_client();signin(client,'owner')
    with client.session_transaction() as s:old=s['auth_token']
    family_signin(client)
    assert old not in staff.tokens and client.get('/workspace').status_code==403
    with client.session_transaction() as s:old_family=s['family_token']
    signin(client,'owner')
    assert old_family not in auth.tokens and client.get('/family/').status_code==302


def test_owner_provisions_only_own_family_and_hashes_password(access):
    app,staff,auth,_,ids=access;client=app.test_client();signin(client,'owner')
    path=f'/families/{ids["mine"]}/account'
    response=client.post(path,data=dict(csrf=csrf(client,path),username='new.parent',password=PASSWORD))
    assert response.status_code==302
    assert auth.writes[0]['center']==staff.center and check_password_hash(auth.writes[0]['password_hash'],PASSWORD)
    assert auth.writes[0]['password_hash']!=PASSWORD
    foreign=f'/families/{ids["foreign"]}/account'
    assert client.get(foreign).status_code==404
    assert client.post(path,data=dict(csrf=csrf(client,path),username='forged',password=PASSWORD,center_id=str(uuid4()))).status_code==400
    signin(client,'attendance')
    assert client.get(path).status_code==403
    family_signin(client)
    assert client.get(path).status_code==403
    assert len(auth.writes)==1


def test_every_business_route_has_an_explicit_policy(access):
    app,*_=access
    assert {r.endpoint for r in app.url_map.iter_rules() if r.endpoint.startswith('center.')}==set(POLICY)


def test_family_is_denied_every_staff_route_and_method(access):
    app,*_=access;client=app.test_client();family_signin(client)
    for rule in app.url_map.iter_rules():
        if not (rule.endpoint.startswith('center.') or rule.endpoint in ('auth.staff','auth.workspace','family_auth.provision')):continue
        for method in rule.methods-{'HEAD','OPTIONS'}:
            response=client.open(url(rule,resource='payments',kind='fee'),method=method,data={'csrf':csrf(client,'/family/')})
            assert response.status_code==403,(rule,method,response.status_code)


def test_attendance_denied_every_billing_route_before_transport_or_database(access):
    app,*_=access;client=app.test_client();signin(client,'attendance')
    for rule in app.url_map.iter_rules():
        if POLICY.get(rule.endpoint)!=BILLING:continue
        for method in rule.methods-{'HEAD','OPTIONS'}:
            response=client.open(url(rule),method=method,data={'csrf':csrf(client,'/workspace')})
            assert response.status_code==403,(rule,method)
    for resource in FINANCIAL:
        for path in (f'/api/{resource}',f'/api/{resource}/{uuid4()}'):
            assert client.get(path).status_code==403
    assert client.get(f'/families/{uuid4()}/notices/new/fee').status_code==403


def test_attendance_cannot_read_saved_fee_notice_or_its_list_preview(access):
    from test_family_profile import FakeFamilies
    from test_notices import FakeNotices
    app,staff,*_=access
    families=FakeFamilies(staff.center,uuid4());family=families.families[0]
    notices=FakeNotices(families);store=notices.factory('',staff.center)
    identity=store.create_draft(dict(family,center_name='Demo'), 'fee','en','PRIVATE BALANCE USD 70',staff.owner['id'])
    app.config['NOTICE_STORE_FACTORY']=notices.factory
    client=app.test_client();signin(client,'attendance')
    root=f'/families/{family["id"]}/notices'
    response=client.get(root)
    assert response.status_code==200 and b'PRIVATE BALANCE' not in response.data
    assert str(identity).encode() not in response.data
    response=client.get(root+'/'+str(identity))
    assert response.status_code==403 and b'PRIVATE BALANCE' not in response.data
    assert client.post(root+'/'+str(identity)+'/sent',data={'csrf':csrf(client,'/workspace')}).status_code==403
    assert notices.notices[0]['status']=='draft'
