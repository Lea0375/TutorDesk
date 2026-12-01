"""TD-24 through the HTTP API: GET /overdue-families (FR-14, NF-7, TC-6.1, TC-6.2).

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
def setup():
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
    return client, first['installment_id']


def pay(client, installment, amount, day):
    r = client.post('/payments', headers=headers(), json={
        'submission_id': str(uuid.uuid4()), 'family_id': FAMILY, 'amount': amount, 'currency': 'USD',
        'channel': 'whish', 'received_on': day,
        'allocations': [{'installment_id': installment, 'amount': amount}]})
    assert r.status_code == 201, r.json


def test_tc_6_2_no_overdue_balances(setup):
    client, _ = setup
    r = client.get('/overdue-families?as_of=2026-10-09', headers=headers())
    assert r.status_code == 200
    assert r.json['families'] == [] and r.json['message'] == 'No overdue balances'


def test_tc_6_1_family_shows_usd_30_overdue(setup):
    client, installment = setup
    pay(client, installment, '30', '2026-10-10')
    r = client.get('/overdue-families?as_of=2026-10-11', headers=headers())
    assert [(f['family_id'], f['overdue'], f['outstanding']) for f in r.json['families']] == \
        [(FAMILY, {'USD': '30'}, {'USD': '70'})]
    assert r.headers['Cache-Control'] == 'no-store'
    details = client.get(f'/families/{FAMILY}/balance?as_of=2026-10-11', headers=headers())
    assert details.json['currencies']['USD'] == {'outstanding': '70', 'overdue': '30'}


def test_nf_7_payment_reflected_on_refresh_within_5_seconds(setup):
    client, installment = setup
    started = time.monotonic()
    pay(client, installment, '30', '2026-10-11')
    r = client.get('/overdue-families?as_of=2026-10-11', headers=headers())
    elapsed = time.monotonic() - started
    assert r.json['families'] == [] and r.json['message'] == 'No overdue balances'
    assert elapsed < 5


def test_roles_centers_and_dates(setup):
    client, _ = setup
    assert client.get('/overdue-families').status_code == 401
    assert client.get('/overdue-families', headers=headers('attendance')).status_code == 403
    assert client.get('/overdue-families?as_of=2026-10-11', headers=headers(center=CENTER_B)).json['families'] == []
    assert client.get('/overdue-families?as_of=11-10-2026', headers=headers()).status_code == 422
    assert client.get('/overdue-families', headers=headers()).status_code == 200


def test_family_balances_list(setup):
    """The website's Billing page: every billed family, per currency."""
    client, _ = setup
    r = client.get('/family-balances?as_of=2026-10-09', headers=headers())
    assert r.status_code == 200 and r.headers['Cache-Control'] == 'no-store'
    assert r.json['families'] == [{'family_id': FAMILY, 'currencies': {'USD': {'outstanding': '100', 'overdue': '0'}}}]  # later payments not counted yet
    assert client.get('/family-balances', headers=headers('attendance')).status_code == 403
    assert client.get('/family-balances?as_of=2026-10-11', headers=headers(center=CENTER_B)).json['families'] == []


def test_family_statement_period(setup):
    """Website fee statements: installments in a period, their payments, older unpaid per currency."""
    client, _ = setup
    r = client.get(f'/families/{FAMILY}/statement?from=2026-10-20&to=2026-10-31', headers=headers())
    assert r.status_code == 200 and r.headers['Cache-Control'] == 'no-store'
    assert [i['amount'] for i in r.json['installments']] == ['40']           # only the one due in the period
    assert r.json['earlier'] == []                                             # the USD 60 one is fully paid
    assert client.get(f'/families/{FAMILY}/statement?from=2026-10-31&to=2026-10-01',
                      headers=headers()).status_code == 422
    assert client.get(f'/families/{FAMILY}/statement?from=x', headers=headers()).status_code == 422
    assert client.get(f'/families/{FAMILY}/statement?from=2026-10-01&to=2026-10-31',
                      headers=headers('attendance')).status_code == 403
