"""TD-26: Money-precision fixture tests (NF-6, TN-6).

Every row of tests/fixtures/money_fixtures.csv is one approved case: a tuition plan,
payments and a date, with the exact results expected. Each case runs through the
Billing service's HTTP API on a real PostgreSQL database, and every amount the
service returns must equal the fixture EXACTLY at the currency's precision
(USD 2 decimals, LBP 0): no rounding is allowed to hide an extra digit.

Needs an EMPTY test database in TEST_DATABASE_URL (wiped and migrated here).
"""
import csv
from decimal import Decimal
import os
from pathlib import Path
import time
import uuid

import jwt
import psycopg
import pytest

from app import create_app
from scripts.migrate import migrate

SECRET = 'test-secret-0123456789abcdef0123456789'
CENTER = str(uuid.uuid4())
FIXTURES = Path(__file__).parent / 'fixtures' / 'money_fixtures.csv'
PRECISION = {'USD': Decimal('0.01'), 'LBP': Decimal('1')}


def load_fixtures():
    with FIXTURES.open(encoding='utf-8', newline='') as f:
        rows = [line for line in f if line.strip() and not line.startswith('#')]
    return list(csv.DictReader(rows))


CASES = load_fixtures()


def headers(role='billing'):
    now = int(time.time())
    return {'Authorization': 'Bearer ' + jwt.encode(
        {'sub': 'td26-fixtures', 'center_id': CENTER, 'role': role, 'iat': now, 'exp': now + 600},
        SECRET, algorithm='HS256')}


def exact(raw, expected, currency, what):
    """raw must equal expected exactly, at the currency's precision, with no hidden extra digits."""
    value = Decimal(str(raw))
    assert value == value.quantize(PRECISION[currency]), f'{what}: {raw} has more decimals than {currency} allows'
    shown = value.quantize(PRECISION[currency])
    assert str(shown) == expected, f'{what}: got {currency} {shown}, fixture says {currency} {expected}'


def pairs(text):
    """'1=59.99|2=40.00' -> {1: '59.99', 2: '40.00'}"""
    return {int(k): v for k, v in (part.split('=') for part in text.split('|'))} if text else {}


@pytest.fixture(scope='module')
def client():
    url = os.environ.get('TEST_DATABASE_URL')
    if not url:
        pytest.skip('TEST_DATABASE_URL not set')
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
    migrate(url)
    return create_app(database_url=url, jwt_secret=SECRET).test_client()


def test_fixture_file_is_well_formed():
    assert len(CASES) >= 30
    assert len({c['id'] for c in CASES}) == len(CASES), 'fixture ids must be unique'
    assert {c['area'] for c in CASES} == {'installment_sum', 'partial_payment', 'overdue'}
    for case in CASES:
        assert case['currency'] in PRECISION, case['id']


@pytest.mark.parametrize('case', CASES, ids=[c['id'] for c in CASES])
def test_money_fixture(client, case):
    currency = case['currency']
    family, enrollment = str(uuid.uuid4()), str(uuid.uuid4())
    assert client.post('/enrollments', headers=headers(), json={
        'enrollment_id': enrollment, 'family_id': family, 'student_id': str(uuid.uuid4()),
        'currency': currency, 'tuition_amount': case['agreed']}).status_code in (201, 422)

    # 1. Installment sums: the plan is saved, or refused with the expected reason and difference
    installments = [dict(zip(('amount', 'due_date'), part.split('@')), currency=currency)
                    for part in case['installments'].split('|')]
    plan = client.post('/tuition-plans', headers=headers(), json={
        'enrollment_id': enrollment, 'currency': currency, 'agreed_amount': case['agreed'],
        'period_start': '2026-10-01', 'period_end': '2026-10-31', 'installments': installments})
    expected = case['plan_result'].split(':')
    if expected[0] == 'rejected':
        assert plan.status_code == 422, f"{case['id']}: plan was saved but the fixture says {case['plan_result']}"
        error = next((e for e in plan.json['errors'] if e['code'] == expected[1]), None)
        assert error, f"{case['id']}: expected {expected[1]}, got {plan.json['errors']}"
        if expected[1] == 'total_mismatch':
            exact(error['difference'], expected[2], currency, f"{case['id']} difference")
            assert error['direction'] == expected[3], case['id']
        plans = client.get(f'/enrollments/{enrollment}/plans', headers=headers()).json['plans']
        assert plans == [], f"{case['id']}: a refused plan must save nothing"
        return
    assert plan.status_code == 201, f"{case['id']}: {plan.json}"
    ids = {i['seq_no']: i['installment_id']
           for i in client.get(f'/enrollments/{enrollment}/plans', headers=headers()).json['plans'][0]['installments']}

    # 2. Partial payments: each is recorded, or refused with the expected reason (and changes nothing)
    for part in filter(None, case['payments'].split('|')):
        spec, _, refusal = part.partition('!')
        amount, rest = spec.split('@', 1)
        received, targets = rest.split('>')
        allocations = []
        for target in targets.split(';'):
            number, _, allocated = target.partition(':')
            allocations.append({'installment_id': ids[int(number)], 'amount': allocated or amount})
        paid = client.post('/payments', headers=headers(), json={
            'submission_id': str(uuid.uuid4()), 'family_id': family, 'amount': amount, 'currency': currency,
            'channel': 'cash', 'received_on': received, 'allocations': allocations})
        if refusal:
            assert paid.status_code == 422, f"{case['id']}: payment {spec} was recorded, fixture says !{refusal}"
            assert refusal in {e['code'] for e in paid.json['errors']}, f"{case['id']}: {paid.json['errors']}"
        else:
            assert paid.status_code == 201, f"{case['id']}: payment {spec} refused: {paid.json}"

    # 3. Balances and overdue on the fixture's date (the center's Beirut date rule, TD-20)
    balance = client.get(f"/families/{family}/balance?as_of={case['as_of']}", headers=headers()).json
    by_number = {i['seq_no']: i for i in balance['installments']}
    for number, amount in pairs(case['remaining']).items():
        exact(by_number[number]['remaining'], amount, currency, f"{case['id']} installment {number} remaining")
    totals = balance['currencies'].get(currency, {'outstanding': '0', 'overdue': '0'})
    if case['outstanding']:
        exact(totals['outstanding'], case['outstanding'], currency, f"{case['id']} outstanding")
    if case['overdue']:
        exact(totals['overdue'], case['overdue'], currency, f"{case['id']} overdue")
    assert set(balance['currencies']) <= {currency}, f"{case['id']}: currencies must never mix"
