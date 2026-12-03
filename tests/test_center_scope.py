from copy import deepcopy
from datetime import datetime,time,timezone
from decimal import Decimal
from uuid import uuid4
import pytest
from tutordesk_app import create_app
from tutordesk_app.center_store import RESOURCES
from test_auth import MemoryStaff,csrf,signin


class FakeCenters:
    def __init__(self,a,b):
        self.a,self.b=a,b
        self.calls=[]
        self.rows={resource:[] for resource in RESOURCES}
        for resource in self.rows:
            for center,tag in ((a,'A-visible'),(b,'B-private')):
                self.rows[resource].append(dict(id=uuid4(),center_id=center,label=tag,parent_name=tag))
        self.sessions=[dict(center_id=c,occurrence_id=self.identity('occurrences',c),class_name=tag,
                           status='scheduled',starts_at=datetime(2026,11,5,14,tzinfo=timezone.utc),timezone='Asia/Beirut',
                           weekday=4,start_time=time(16),end_time=time(17),available_places=2)
                       for c,tag in ((a,'A-visible'),(b,'B-private'))]
        self.writes=[]

    def identity(self,resource,center):
        return next(r['id'] for r in self.rows[resource] if r['center_id']==center)

    def factory(self,url,center):
        self.calls.append(center)
        state=self
        class Bound:
            def list_records(self,resource,after=None,limit=100):
                return dict(items=[deepcopy(r) for r in state.rows[resource] if r['center_id']==center][:limit],next_cursor=None)
            def get_record(self,resource,identity):
                return next((deepcopy(r) for r in state.rows[resource] if r['center_id']==center and r['id']==identity),None)
            def update_record(self,resource,identity,values):
                for row in state.rows[resource]:
                    if row['center_id']==center and row['id']==identity:
                        row.update(values);state.writes.append((resource,identity));return deepcopy(row)
                return None
            def availability(self):return [deepcopy(s) for s in state.sessions if s['center_id']==center]
            def billing(self):return [dict(r,usd_remaining=Decimal('10.50'),lbp_remaining=Decimal('100000'),usd_overdue=Decimal('0'),lbp_overdue=Decimal('0'))
                                      for r in state.rows['families'] if r['center_id']==center]
            def family_billing(self,identity):
                family=self.get_record('families',identity)
                return dict(family=family,installments=[]) if family else None
            def enroll(self,fields):
                if self.get_record('occurrences',fields['occurrence_id']) is None:raise LookupError
                state.writes.append(('enrollment',center));return uuid4()
            def enrollment_receipt(self,identity):return None
        return Bound()


@pytest.fixture
def center_setup():
    auth=MemoryStaff();other=uuid4()
    outsider=auth.add('other.owner','owner_manager',center=other);outsider['center_name']='Center B'
    data=FakeCenters(auth.center,other)
    app=create_app({'TESTING':True,'AUTH_REPOSITORY':auth,'CENTER_REPOSITORY_FACTORY':data.factory})
    return app,auth,data


@pytest.mark.parametrize('resource',list(RESOURCES))
def test_lists_and_direct_ids_are_scoped(center_setup,resource):
    app,auth,data=center_setup;client=app.test_client();signin(client,'owner')
    response=client.get('/api/'+resource)
    assert response.status_code==200 and b'A-visible' in response.data and b'B-private' not in response.data
    own=data.identity(resource,data.a);other=data.identity(resource,data.b)
    assert client.get(f'/api/{resource}/{own}').status_code==200
    denied=client.get(f'/api/{resource}/{other}')
    absent=client.get(f'/api/{resource}/{uuid4()}')
    assert denied.status_code==absent.status_code==404
    assert denied.json==absent.json=={'error':'Not found.'}
    assert all(center==auth.center for center in data.calls)


def test_center_a_billing_has_no_center_b_family(center_setup):
    app,_,data=center_setup;client=app.test_client();signin(client,'owner')
    page=client.get('/billing')
    assert page.status_code==200 and b'A-visible' in page.data and b'B-private' not in page.data
    assert b'10.50' in page.data and b'100000' in page.data
    foreign=data.identity('families',data.b)
    assert client.get(f'/billing/families/{foreign}').status_code==404
    assert b'B-private' not in client.get(f'/billing/families/{foreign}').data


def test_browser_center_claims_cannot_change_server_center(center_setup):
    app,auth,data=center_setup;client=app.test_client();signin(client,'owner')
    with client.session_transaction() as s:s['center_id']=str(data.b)
    page=client.get('/api/families',headers={'X-Center-ID':str(data.b)})
    assert page.status_code==200 and b'B-private' not in page.data
    assert client.get('/api/families?center_id='+str(data.b)).status_code==400
    assert data.calls and all(c==auth.center for c in data.calls)


@pytest.mark.parametrize('resource,values',[('families',{'parent_name':'Changed'}),('students',{'first_name':'Changed'}),('classes',{'max_enrollment':30})])
def test_cross_center_writes_reject_known_id_and_leave_record_unchanged(center_setup,resource,values):
    app,_,data=center_setup;client=app.test_client();signin(client,'owner')
    token=csrf(client,'/workspace');foreign=data.identity(resource,data.b)
    original=deepcopy(data.rows[resource])
    response=client.patch(f'/api/{resource}/{foreign}',json=values,headers={'X-CSRF-Token':token})
    assert response.status_code==404 and response.json=={'error':'Not found.'}
    assert data.rows[resource]==original and not data.writes
    own=data.identity(resource,data.a)
    assert client.patch(f'/api/{resource}/{own}',json=values,headers={'X-CSRF-Token':token}).status_code==200


def test_forged_center_and_relation_fields_are_not_writable(center_setup):
    app,_,data=center_setup;client=app.test_client();signin(client,'owner')
    token=csrf(client,'/workspace');own=data.identity('families',data.a)
    assert client.patch(f'/api/families/{own}',json={'center_id':str(data.b)},headers={'X-CSRF-Token':token}).status_code==400
    assert client.patch(f'/api/families/{own}',json={'id':str(data.identity('families',data.b))},headers={'X-CSRF-Token':token}).status_code==422
    assert not data.writes


def test_cross_center_enrollment_destination_is_rejected_without_writes(center_setup):
    app,_,data=center_setup;client=app.test_client();signin(client,'owner')
    response=client.post('/enrollment',data={'csrf':csrf(client,'/enrollment'),
        'first_name':'Student','last_name':'Test','parent_name':'Parent','phone':'71111111','email':'',
        'occurrence_id':str(data.identity('occurrences',data.b)),'tuition_amount':'100','currency':'USD','language':'en'})
    assert response.status_code==404 and not data.writes and b'B-private' not in response.data
    assert client.get('/classes').status_code==200 and b'B-private' not in client.get('/classes').data


def test_anonymous_and_wrong_role_are_denied(center_setup):
    app,_,data=center_setup;client=app.test_client()
    assert client.get('/api/families').status_code==401
    assert client.get('/billing').status_code==302
    signin(client,'attendance')
    assert client.get('/billing').status_code==403
    assert client.get('/api/payments').status_code==403


def test_scope_does_not_expose_credentials_or_accept_unbounded_queries(center_setup):
    app,_,_=center_setup;client=app.test_client();signin(client,'owner')
    assert client.get('/api/staff_credentials').status_code==404
    assert client.get('/api/staff_sessions').status_code==404
    assert client.get('/api/families?limit=999999').status_code==400
    assert client.get('/api/families?after=invalid').status_code==400


def test_money_format_preserves_large_exact_decimal(center_setup):
    app,_,_=center_setup
    assert app.jinja_env.filters['money'](Decimal('9999999999999999.99'),'USD')=='9999999999999999.99'


def test_api_serializes_database_times_and_exact_money(center_setup):
    app,_,_=center_setup
    text=app.json.dumps({'starts':time(16),'amount':Decimal('9999999999999999.99')})
    assert '16:00:00' in text and '"9999999999999999.99"' in text


def test_all_business_endpoints_register_the_center_scope_hook(center_setup):
    app,_,_=center_setup
    from tutordesk_app.center_routes import signed_in_center
    # Auth routes have their own reviewed TD-4 guards; only these exact routes
    # and data-free health/home/static routes are exempt from the business hook.
    reviewed={'accounts.account_access','accounts.centers','accounts.password','accounts.setup','accounts.invite','accounts.family_access','accounts.create_staff','accounts.edit_staff','ui.account','ui.help_page','static','home','live','ready','auth.login','auth.logout','auth.workspace','auth.staff',
              'family_auth.login','family_auth.logout','family_auth.provision'}
    for rule in app.url_map.iter_rules():
        if rule.endpoint in reviewed:continue
        if rule.endpoint.startswith('family_portal.'):
            from tutordesk_app.family_portal import signed_in_family
            assert signed_in_family in app.before_request_funcs.get('family_portal',[])
            continue
        blueprint=rule.endpoint.rsplit('.',1)[0]
        assert signed_in_center in app.before_request_funcs.get(blueprint,[]),rule.endpoint
