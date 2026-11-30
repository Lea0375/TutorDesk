"""TD-18 through the Billing service's HTTP API (FR-10, UC-5, TC-5.1/5.3/5.4).

Needs an EMPTY PostgreSQL database for tests in TEST_DATABASE_URL; it is
wiped and migrated at the start. Never point it at a real database.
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


def token(center=CENTER_A, role='billing'):
    now = int(time.time())
    return jwt.encode({'sub': 'staff-maya', 'center_id': center, 'role': role,
                       'iat': now, 'exp': now + 600}, SECRET, algorithm='HS256')


def auth(**kw):
    return {'Authorization': 'Bearer ' + token(**kw)}


@pytest.fixture(scope='module')
def client():
    url = os.environ.get('TEST_DATABASE_URL')
    if not url:
        pytest.skip('TEST_DATABASE_URL not set')
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
    migrate(url)
    return create_app(database_url=url, jwt_secret=SECRET).test_client()


@pytest.fixture(scope='module')
def usd60(client):
    """Family with a USD 100 plan: USD 60 due 10 Oct + USD 40 due 25 Oct. Returns the 60 installment."""
    enrollment = str(uuid.uuid4())
    r = client.post('/enrollments', headers=auth(role='manager'), json={
        'enrollment_id': enrollment, 'family_id': FAMILY, 'student_id': str(uuid.uuid4()),
        'currency': 'USD', 'tuition_amount': '100'})
    assert r.status_code == 201, r.json
    r = client.post('/tuition-plans', headers=auth(), json={
        'enrollment_id': enrollment, 'currency': 'USD', 'agreed_amount': '100',
        'period_start': '2026-10-01', 'period_end': '2026-10-31',
        'installments': [{'amount': '60', 'currency': 'USD', 'due_date': '2026-10-10'},
                         {'amount': '40', 'currency': 'USD', 'due_date': '2026-10-25'}]})
    assert r.status_code == 201, r.json
    rows = client.get(f'/families/{FAMILY}/installments', headers=auth()).json
    return next(i['installment_id'] for i in rows if i['amount'] == '60.00' or i['amount'] == '60')


def payment(inst, amount='30', currency='USD', channel='whish', alloc=None):
    return {'submission_id': str(uuid.uuid4()), 'family_id': FAMILY, 'amount': amount,
            'currency': currency, 'channel': channel, 'received_on': '2026-10-10',
            'allocations': [{'installment_id': inst, 'amount': alloc or amount}]}


def remaining(client, inst):
    rows = client.get(f'/families/{FAMILY}/installments', headers=auth()).json
    return next(i['remaining'] for i in rows if i['installment_id'] == inst)


def codes(response):
    return {(e['field'], e['code']) for e in response.json['errors']}


def test_tc_5_1_record_and_allocate(client, usd60):
    r = client.post('/payments', headers=auth(), json=payment(usd60))
    assert r.status_code == 201, r.json
    p = r.json['payment']
    assert (p['amount'], p['currency'], p['channel'], p['received_on'], p['recorded_by']) == \
        ('30', 'USD', 'whish', '2026-10-10', 'staff-maya')
    assert remaining(client, usd60) == '30'
    again = client.get(f"/payments/{p['id']}", headers=auth())
    assert again.status_code == 200 and again.json['payment']['id'] == p['id']


def test_tc_5_3_lbp_on_usd_installment_blocked(client, usd60):
    r = client.post('/payments', headers=auth(), json=payment(usd60, '1000000', 'LBP', 'cash'))
    assert r.status_code == 422
    assert ('allocations[0].installment_id', 'currency_mismatch') in codes(r)
    assert remaining(client, usd60) == '30'


@pytest.mark.parametrize('form_change, expected', [
    ({'amount': '-30'}, ('amount', 'must_be_positive')),
    ({'channel': 'card'}, ('channel', 'unsupported_channel')),
    ({'amount': '40', 'alloc': '40'}, ('allocations[0].amount', 'exceeds_outstanding')),
])
def test_tc_5_4_rejected_and_balance_stays(client, usd60, form_change, expected):
    kw = {'amount': form_change.get('amount', '30'), 'channel': form_change.get('channel', 'whish'),
          'alloc': form_change.get('alloc', '30')}
    r = client.post('/payments', headers=auth(), json=payment(usd60, **kw))
    assert r.status_code == 422
    assert expected in codes(r)
    assert remaining(client, usd60) == '30'


def test_payment_without_allocation_rejected(client, usd60):
    form = payment(usd60, '10')
    del form['allocations']
    r = client.post('/payments', headers=auth(), json=form)
    assert r.status_code == 422 and ('allocations', 'required') in codes(r)


def test_sign_in_required(client, usd60):
    assert client.post('/payments', json=payment(usd60)).status_code == 401
    bad = {'Authorization': 'Bearer ' + jwt.encode({'sub': 'x', 'center_id': CENTER_A, 'role': 'billing',
                                                    'exp': int(time.time()) + 60}, 'wrong-secret-' * 3,
                                                   algorithm='HS256')}
    assert client.post('/payments', headers=bad, json=payment(usd60)).status_code == 401


def test_attendance_role_cannot_record_payment(client, usd60):
    """TC-8.3: an attendance-only role is denied and no payment is created."""
    r = client.post('/payments', headers=auth(role='attendance'), json=payment(usd60, '10'))
    assert r.status_code == 403
    assert remaining(client, usd60) == '30'


def test_other_center_sees_nothing(client, usd60):
    """NF-1: Center B's staff can't pay Center A's installment or see its balance."""
    r = client.post('/payments', headers=auth(center=CENTER_B), json=payment(usd60, '10'))
    assert r.status_code == 422
    assert ('family_id', 'not_found') in codes(r)
    assert client.get(f'/families/{FAMILY}/installments', headers=auth(center=CENTER_B)).json == []
