"""TD-20 through the HTTP API: GET /families/<id>/balance (FR-12, A3, TC-6.1).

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
CENTER_A, CENTER_B = str(uuid.uuid4()), str(uuid.uuid4())
FAMILY = str(uuid.uuid4())


def headers(role='billing', center=CENTER_A):
    now = int(time.time())
    return {'Authorization': 'Bearer ' + jwt.encode(
        {'sub': 'staff-maya', 'center_id': center, 'role': role, 'iat': now, 'exp': now + 600},
        SECRET, algorithm='HS256')}


@pytest.fixture(scope='module')
def client():
    url = os.environ.get('TEST_DATABASE_URL')
    if not url:
        pytest.skip('TEST_DATABASE_URL not set')
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
    migrate(url)
    client = create_app(database_url=url, jwt_secret=SECRET).test_client()
    enrollment = str(uuid.uuid4())
    assert client.post('/enrollments', headers=headers('manager'), json={
        'enrollment_id': enrollment, 'family_id': FAMILY, 'student_id': str(uuid.uuid4()),
        'currency': 'USD', 'tuition_amount': '100'}).status_code == 201
    assert client.post('/tuition-plans', headers=headers(), json={
        'enrollment_id': enrollment, 'currency': 'USD', 'agreed_amount': '100',
        'period_start': '2026-10-01', 'period_end': '2026-10-31',
        'installments': [{'amount': '60', 'currency': 'USD', 'due_date': '2026-10-10'},
                         {'amount': '40', 'currency': 'USD', 'due_date': '2026-10-25'}]}).status_code == 201
    first = client.get(f'/families/{FAMILY}/balance?as_of=2026-10-11', headers=headers()).json['installments'][0]
    assert client.post('/payments', headers=headers(), json={
        'submission_id': str(uuid.uuid4()), 'family_id': FAMILY, 'amount': '30', 'currency': 'USD',
        'channel': 'whish', 'received_on': '2026-10-10',
        'allocations': [{'installment_id': first['installment_id'], 'amount': '30'}]}).status_code == 201
    return client


def test_tc_6_1_overdue_and_outstanding_on_11_october(client):
    r = client.get(f'/families/{FAMILY}/balance?as_of=2026-10-11', headers=headers())
    assert r.status_code == 200
    assert r.json['currencies'] == {'USD': {'outstanding': '70', 'overdue': '30'}}
    assert [(i['remaining'], i['is_overdue']) for i in r.json['installments']] == [('30', True), ('40', False)]


def test_tc_6_2_nothing_overdue_before_due_dates(client):
    r = client.get(f'/families/{FAMILY}/balance?as_of=2026-10-10', headers=headers())
    assert r.json['currencies']['USD']['overdue'] == '0'


def test_default_date_is_today(client):
    r = client.get(f'/families/{FAMILY}/balance', headers=headers())
    assert r.status_code == 200 and r.json['as_of']


def test_bad_date_rejected(client):
    r = client.get(f'/families/{FAMILY}/balance?as_of=11/10/2026', headers=headers())
    assert r.status_code == 422 and r.json['errors'][0]['field'] == 'as_of'


def test_roles_and_centers(client):
    assert client.get(f'/families/{FAMILY}/balance').status_code == 401
    assert client.get(f'/families/{FAMILY}/balance', headers=headers('attendance')).status_code == 403
    other = client.get(f'/families/{FAMILY}/balance?as_of=2026-10-11', headers=headers(center=CENTER_B))
    assert other.json['currencies'] == {} and other.json['installments'] == []
