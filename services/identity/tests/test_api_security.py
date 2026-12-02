import time
import jwt
import pytest
from app import create_app

SECRET='test-only-identity-secret-at-least-32-characters'


@pytest.fixture
def client():return create_app('postgresql://unused',SECRET).test_client()


def test_public_cannot_call_identity_login_or_sessions(client):
    for endpoint in ('staff/login','staff/resolve','staff/revoke','owner/assign_role'):
        assert client.post('/v1/'+endpoint,json={}).status_code==401


def test_regular_service_token_is_not_a_website_identity_token(client):
    token=jwt.encode({'sub':'staff','center_id':'x','role':'manager','exp':int(time.time())+60},SECRET,algorithm='HS256')
    assert client.post('/v1/staff/login',json={},headers={'Authorization':'Bearer '+token}).status_code==401


def test_expired_website_token_is_rejected(client):
    token=jwt.encode({'sub':'website','aud':'identity','iss':'tutordesk-web','exp':int(time.time())-1},SECRET,algorithm='HS256')
    assert client.post('/v1/staff/login',json={},headers={'Authorization':'Bearer '+token}).status_code==401
