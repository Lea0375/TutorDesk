"""TD-25 through the HTTP API (FR-9, EX-4.3, TC-4.4).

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
CENTER = str(uuid.uuid4())
FAMILY, ENROLLMENT = str(uuid.uuid4()), str(uuid.uuid4())


def headers(role='billing'):
    now = int(time.time())
    return {'Authorization': 'Bearer ' + jwt.encode(
        {'sub': 'staff-maya', 'center_id': CENTER, 'role': role, 'iat': now, 'exp': now + 600},
        SECRET, algorithm='HS256')}


def plan(installments):
    return {'enrollment_id': ENROLLMENT, 'currency': 'USD', 'agreed_amount': '100',
            'period_start': '2026-10-01', 'period_end': '2026-10-31', 'installments': installments}


@pytest.fixture(scope='module')
def client():
    url = os.environ.get('TEST_DATABASE_URL')
    if not url:
        pytest.skip('TEST_DATABASE_URL not set')
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
    migrate(url)
    client = create_app(database_url=url, jwt_secret=SECRET).test_client()
    # Billing staff may register the enrollment (the website does it before the first plan)
    r = client.post('/enrollments', headers=headers(), json={
        'enrollment_id': ENROLLMENT, 'family_id': FAMILY, 'student_id': str(uuid.uuid4()),
        'currency': 'USD', 'tuition_amount': '100'})
    assert r.status_code == 201
    assert client.post('/tuition-plans', headers=headers(), json=plan(
        [{'amount': '60', 'currency': 'USD', 'due_date': '2026-10-10'},
         {'amount': '40', 'currency': 'USD', 'due_date': '2026-10-25'}])).status_code == 201
    return client


def current(client):
    return client.get(f'/enrollments/{ENROLLMENT}/plans', headers=headers()).json['plans'][0]


def test_tc_4_4_paid_plan_refused_unchanged_with_allocation_shown(client):
    first = current(client)['installments'][0]['installment_id']
    assert current(client)['locked'] is False
    assert client.post('/payments', headers=headers(), json={
        'submission_id': str(uuid.uuid4()), 'family_id': FAMILY, 'amount': '30', 'currency': 'USD',
        'channel': 'whish', 'received_on': '2026-10-10',
        'allocations': [{'installment_id': first, 'amount': '30'}]}).status_code == 201
    assert current(client)['locked'] is True

    r = client.post('/tuition-plans', headers=headers(), json=plan(
        [{'amount': '100', 'currency': 'USD', 'due_date': '2026-10-10'}]))
    assert r.status_code == 422
    error = next(e for e in r.json['errors'] if e['code'] == 'plan_has_payments')
    assert 'adjustment policy' in error['message']
    shown = r.json['existing_plan']
    assert [(i['amount'], i['allocated']) for i in shown['installments']] == [('60', '30'), ('40', '0')]
    assert shown['installments'][0]['allocations'][0]['amount'] == '30'
    # the plan and allocation stay exactly as they were
    assert [(i['amount'], i['allocated']) for i in current(client)['installments']] == [('60', '30'), ('40', '0')]


def test_plans_endpoint_roles_and_no_cache(client):
    assert client.get(f'/enrollments/{ENROLLMENT}/plans').status_code == 401
    assert client.get(f'/enrollments/{ENROLLMENT}/plans', headers=headers('attendance')).status_code == 403
    r = client.get(f'/enrollments/{ENROLLMENT}/plans', headers=headers())
    assert r.headers['Cache-Control'] == 'no-store'
    assert client.get('/enrollments/not-a-uuid/plans', headers=headers()).status_code == 404
