"""TD-19 through the HTTP API, with real commits: a retry after a restart
(TC-5.2) and a double click on Save (two identical requests at once).

Needs an EMPTY test database in TEST_DATABASE_URL (wiped and migrated here).
"""
import os
import threading
import time
import uuid

import jwt
import psycopg
import pytest

from app import create_app
from scripts.migrate import migrate

SECRET = 'test-secret-0123456789abcdef0123456789'
CENTER = str(uuid.uuid4())
FAMILY = str(uuid.uuid4())


def headers(role='billing'):
    now = int(time.time())
    return {'Authorization': 'Bearer ' + jwt.encode(
        {'sub': 'staff-maya', 'center_id': CENTER, 'role': role, 'iat': now, 'exp': now + 600},
        SECRET, algorithm='HS256')}


@pytest.fixture(scope='module')
def url():
    url = os.environ.get('TEST_DATABASE_URL')
    if not url:
        pytest.skip('TEST_DATABASE_URL not set')
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
    migrate(url)
    return url


@pytest.fixture(scope='module')
def installment(url):
    client = create_app(database_url=url, jwt_secret=SECRET).test_client()
    enrollment = str(uuid.uuid4())
    assert client.post('/enrollments', headers=headers('manager'), json={
        'enrollment_id': enrollment, 'family_id': FAMILY, 'student_id': str(uuid.uuid4()),
        'currency': 'USD', 'tuition_amount': '100'}).status_code == 201
    r = client.post('/tuition-plans', headers=headers(), json={
        'enrollment_id': enrollment, 'currency': 'USD', 'agreed_amount': '100',
        'period_start': '2026-10-01', 'period_end': '2026-10-31',
        'installments': [{'amount': '100', 'currency': 'USD', 'due_date': '2026-10-10'}]})
    assert r.status_code == 201, r.json
    return client.get(f'/families/{FAMILY}/installments', headers=headers()).json[0]['installment_id']


def form(inst, submission, amount='30'):
    return {'submission_id': submission, 'family_id': FAMILY, 'amount': amount, 'currency': 'USD',
            'channel': 'whish', 'received_on': '2026-10-10',
            'allocations': [{'installment_id': inst, 'amount': amount}]}


def payments_with(url, submission):
    with psycopg.connect(url) as conn:
        return conn.execute('SELECT count(*) FROM payments WHERE submission_id = %s', (submission,)).fetchone()[0]


def test_tc_5_2_retry_after_restart_returns_original(url, installment):
    submission = str(uuid.uuid4())
    first = create_app(database_url=url, jwt_secret=SECRET).test_client().post(
        '/payments', headers=headers(), json=form(installment, submission))
    assert first.status_code == 201 and first.json['created'] is True
    # The reply is lost and the service restarts: a brand-new app instance gets the retry.
    restarted = create_app(database_url=url, jwt_secret=SECRET).test_client()
    retry = restarted.post('/payments', headers=headers(), json=form(installment, submission))
    assert retry.status_code == 200 and retry.json['created'] is False
    assert retry.json['payment']['id'] == first.json['payment']['id']
    assert payments_with(url, submission) == 1


def test_double_click_creates_exactly_one_payment(url, installment):
    submission = str(uuid.uuid4())
    clicks, results = 6, []
    start = threading.Barrier(clicks)

    def click():
        client = create_app(database_url=url, jwt_secret=SECRET).test_client()
        start.wait()   # all requests leave at the same instant
        results.append(client.post('/payments', headers=headers(), json=form(installment, submission, '10')))

    threads = [threading.Thread(target=click) for _ in range(clicks)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert payments_with(url, submission) == 1
    assert sorted(r.status_code for r in results) == [200] * (clicks - 1) + [201]
    assert len({r.json['payment']['id'] for r in results}) == 1   # every click sees the same receipt
