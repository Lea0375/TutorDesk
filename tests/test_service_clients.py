"""Website uses services without opening its former business database."""
from datetime import date,datetime,time,timezone
from decimal import Decimal
from uuid import uuid4

import jwt
import psycopg
import pytest
from tutordesk_app import create_app
from tutordesk_app.service_wire import pack,unpack
from tutordesk_app.service_client import call,IdentityRepository
from tutordesk_app.service_client import configured

SECRET='test-only-microservices-secret-at-least-32'


def test_database_helpers_can_check_configuration_without_a_web_request(monkeypatch):
    monkeypatch.delenv('ACADEMIC_URL',raising=False)
    assert not configured('ACADEMIC')


def test_wire_preserves_ids_dates_times_and_exact_money():
    value={'id':uuid4(),'amount':Decimal('120.50'),'day':date(2026,12,3),
           'at':datetime.now(timezone.utc),'time':time(16,30),'nested':[Decimal('120000000')]}
    assert unpack(pack(value))==value


def test_manager_login_classes_and_logout_do_not_query_old_database(monkeypatch):
    actor={'id':uuid4(),'center_id':uuid4(),'access_role':'owner_manager','auth_version':1,
           'full_name':'Demo Manager','center_name':'Test Center'}
    seen=[]
    def identity(path,token,body):
        claims=jwt.decode(token,SECRET,algorithms=['HS256'],audience='identity',issuer='tutordesk-web')
        assert claims['sub']=='website'
        seen.append(path)
        if path.endswith('/login'):return 200,{'result':'opaque-test-token'}
        if path.endswith('/resolve'):return 200,{'result':pack(actor)}
        return 200,{'result':None}
    def academic(path,token,body):
        claims=jwt.decode(token,SECRET,algorithms=['HS256'])
        assert claims['center_id']==str(actor['center_id'])
        assert claims['role']=='manager'
        seen.append(path)
        return 200,{'result':[]}
    app=create_app({'TESTING':True,'DATABASE_URL':'must-not-be-used','IDENTITY_URL':'http://identity',
                    'ACADEMIC_URL':'http://academic','SERVICE_JWT_SECRET':SECRET,
                    'IDENTITY_TRANSPORT':identity,'ACADEMIC_TRANSPORT':academic})
    def forbidden(*args,**kwargs):raise AssertionError('Website queried former business tables')
    monkeypatch.setattr(psycopg,'connect',forbidden)
    client=app.test_client()
    with client.session_transaction() as session:session['csrf']='csrf-test'
    assert client.post('/login',data={'csrf':'csrf-test','username':'demo@tutordesk.test','password':'test-password'}).status_code==302
    assert client.get('/workspace').status_code==200
    assert client.get('/classes').status_code==200
    assert client.get('/classes/manage').status_code==200
    assert client.get('/families').status_code==200
    with client.session_transaction() as session:session['csrf']='logout-test'
    assert client.post('/logout',data={'csrf':'logout-test'}).status_code==302
    assert '/v1/staff/login' in seen and '/v1/staff/revoke' in seen
    assert '/v1/center/availability' in seen


def test_configured_academic_failure_never_uses_legacy_data(monkeypatch):
    actor={'id':uuid4(),'center_id':uuid4(),'access_role':'owner_manager'}
    app=create_app({'TESTING':True,'ACADEMIC_URL':'http://academic','SERVICE_JWT_SECRET':SECRET,
                    'ACADEMIC_TRANSPORT':lambda *args:(503,{'code':'unavailable'})})
    with app.test_request_context():
        from flask import g
        g.staff=actor
        with pytest.raises(psycopg.OperationalError):call('ACADEMIC','/v1/classes/list_classes',{})


def test_identity_login_never_returns_a_password_hash():
    app=create_app({'TESTING':True,'IDENTITY_URL':'http://identity','SERVICE_JWT_SECRET':SECRET,
                    'IDENTITY_TRANSPORT':lambda *args:(200,{'result':'opaque-session'})})
    with app.test_request_context():
        assert IdentityRepository('staff').authenticate('demo@example.test','private-password')=='opaque-session'
