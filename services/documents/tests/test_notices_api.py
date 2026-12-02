"""Documents service API: the parent notice log (TD-29 rules, now in their own service).

Needs an EMPTY test database in TEST_DATABASE_URL (wiped and migrated here).
"""
import os
import time
import uuid

import jwt
import psycopg
import pytest

from app import create_app
from scripts.migrate import migrate

SECRET = 'test-secret-0123456789abcdef0123456789'
CENTER, OTHER = str(uuid.uuid4()), str(uuid.uuid4())
STAFF = str(uuid.uuid4())


def headers(role='manager', center=CENTER, sub=STAFF):
    now = int(time.time())
    return {'Authorization': 'Bearer ' + jwt.encode({'sub': sub, 'center_id': center, 'role': role,
                                                     'iat': now, 'exp': now + 600}, SECRET, algorithm='HS256')}


def notice(**changes):
    data = {'kind': 'fee', 'language': 'fr', 'recipient_name': 'Nadine Haddad', 'recipient_phone': '+961 3 123 456',
            'recipient_email': None, 'body': 'Bonjour Nadine,\n- USD 70.00 restant dû'}
    data.update(changes)
    return data


@pytest.fixture(scope='module')
def client():
    url = os.environ.get('TEST_DATABASE_URL')
    if not url:
        pytest.skip('TEST_DATABASE_URL not set')
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
    migrate(url)
    return create_app(database_url=url, jwt_secret=SECRET).test_client()


def test_health(client):
    assert client.get('/health/ready').status_code == 200


def test_sign_in_required(client):
    family = uuid.uuid4()
    assert client.get(f'/families/{family}/notices').status_code == 401
    bad = {'Authorization': 'Bearer ' + jwt.encode({'sub': STAFF, 'center_id': CENTER, 'role': 'manager',
                                                    'exp': int(time.time()) + 60}, 'wrong-secret-' * 4, algorithm='HS256')}
    assert client.get(f'/families/{family}/notices', headers=bad).status_code == 401


def test_draft_then_sent_once(client):
    family = uuid.uuid4()
    made = client.post(f'/families/{family}/notices', headers=headers(), json=notice())
    assert made.status_code == 201, made.json
    saved = made.json
    assert saved['status'] == 'draft' and saved['sent_at'] is None and saved['language'] == 'fr'
    listed = client.get(f'/families/{family}/notices', headers=headers()).json['notices']
    assert [n['id'] for n in listed] == [saved['id']]

    first = client.post(f"/families/{family}/notices/{saved['id']}/sent", headers=headers())
    assert first.status_code == 200 and first.json['result'] == 'sent'
    assert first.json['notice']['status'] == 'sent' and first.json['notice']['sent_by'] == STAFF
    again = client.post(f"/families/{family}/notices/{saved['id']}/sent", headers=headers())
    assert again.json['result'] == 'already_sent'
    assert again.json['notice']['sent_at'] == first.json['notice']['sent_at']      # unchanged


def test_no_contact_is_refused(client):                                            # EX-7.1
    answer = client.post(f'/families/{uuid.uuid4()}/notices', headers=headers(),
                         json=notice(recipient_phone=None, recipient_email=''))
    assert answer.status_code == 422 and answer.json['errors'][0]['code'] == 'no_contact'


@pytest.mark.parametrize('change, code', [({'kind': 'invoice'}, 'invalid'), ({'language': 'de'}, 'invalid'),
                                          ({'body': '   '}, 'text_required'), ({'body': 'x' * 4001}, 'text_required'),
                                          ({'recipient_name': ''}, 'required')])
def test_invalid_notices_are_refused(client, change, code):
    answer = client.post(f'/families/{uuid.uuid4()}/notices', headers=headers(), json=notice(**change))
    assert answer.status_code == 422 and answer.json['errors'][0]['code'] == code


def test_roles_follow_the_notice_kind(client):
    family = uuid.uuid4()
    assert client.post(f'/families/{family}/notices', headers=headers('attendance'), json=notice()).status_code == 403
    assert client.post(f'/families/{family}/notices', headers=headers('billing'),
                       json=notice(kind='lesson')).status_code == 403
    lesson = client.post(f'/families/{family}/notices', headers=headers('attendance'), json=notice(kind='lesson')).json
    assert client.post(f"/families/{family}/notices/{lesson['id']}/sent", headers=headers('billing')).status_code == 403
    assert client.post(f"/families/{family}/notices/{lesson['id']}/sent", headers=headers('attendance')).status_code == 200


def test_other_center_sees_nothing(client):                                        # NF-1
    family = uuid.uuid4()
    saved = client.post(f'/families/{family}/notices', headers=headers(), json=notice()).json
    other = headers(center=OTHER)
    assert client.get(f'/families/{family}/notices', headers=other).json['notices'] == []
    assert client.get(f"/families/{family}/notices/{saved['id']}", headers=other).status_code == 404
    assert client.post(f"/families/{family}/notices/{saved['id']}/sent", headers=other).status_code == 404
    assert client.get(f"/families/{family}/notices/{saved['id']}", headers=headers()).json['status'] == 'draft'


def test_wrong_family_or_bad_ids_are_not_found(client):
    family = uuid.uuid4()
    saved = client.post(f'/families/{family}/notices', headers=headers(), json=notice()).json
    assert client.get(f"/families/{uuid.uuid4()}/notices/{saved['id']}", headers=headers()).status_code == 404
    assert client.get('/families/not-a-uuid/notices', headers=headers()).status_code == 404
