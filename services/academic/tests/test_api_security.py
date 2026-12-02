import time
from uuid import uuid4
import jwt
import pytest
from app import create_app,OPERATIONS

SECRET='test-only-academic-secret-at-least-32-characters'


@pytest.fixture
def client():return create_app('postgresql://unused',SECRET).test_client()


def headers(role='attendance',**claims):
    payload={'sub':str(uuid4()),'center_id':str(uuid4()),'role':role,'exp':int(time.time())+60}
    payload.update(claims)
    return {'Authorization':'Bearer '+jwt.encode(payload,SECRET,algorithm='HS256')}


def test_unsigned_requests_are_rejected_before_database_access(client):
    assert client.post('/v1/classes/list_classes',json={}).status_code==401


@pytest.mark.parametrize('resource,operation',[('center','connect'),('center','billing'),('notices','fee_balances'),('staff','credential')])
def test_non_allowlisted_methods_are_unreachable(client,resource,operation):
    assert client.post(f'/v1/{resource}/{operation}',json={},headers=headers()).status_code==404


def test_billing_cannot_write_classes_and_parent_cannot_read_staff_data(client):
    assert client.post('/v1/classes/create_class',json={},headers=headers('billing')).status_code==403
    assert client.post('/v1/classes/list_classes',json={},headers=headers('family',family_id=str(uuid4()))).status_code==403


def test_browser_cannot_choose_a_center(client):
    assert client.post('/v1/classes/list_classes',json={'center_id':str(uuid4())},headers=headers()).status_code==422


def test_family_id_must_be_signed(client):
    assert client.post('/v1/portal/children',json={},headers=headers('family')).status_code==401
