"""TD-24: Overdue families list and family balance details (FR-14, NF-7, EX-6.1).

AC1 (TC-6.1): TC-6.1 data on 11 Oct -> the family shows USD 30 overdue.
AC2 (TC-6.2): no overdue installments -> "No overdue balances".
AC3 (NF-7):   a newly confirmed payment shows on the next refresh, within 5 seconds.

Part 1 uses a stand-in Billing service (no database needed).
Part 2 runs the real Billing service (services/billing) and the website against one
PostgreSQL, Billing in its own schema exactly as on Render. It needs DATABASE_URL
(website migrations applied) and PyJWT; it is skipped otherwise.
"""
import base64
import hashlib
import hmac
import importlib.util
import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from tutordesk_app import create_app
from tutordesk_app.billing_client import service_token
from tutordesk_app.translations import CATALOGS, OVERDUE, PARTS
from test_auth import MemoryStaff, signin

SECRET = 'test-billing-secret-0123456789abcdef0123'
ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- Part 1: stand-in Billing

class FakeNames:
    def __init__(self, center, families=None, students=None):
        self.center = center
        self.data = families or {}           # id -> dict(parent_name, phone, email)
        self.student_names = students or {}  # id -> name
        self.fail = False

    def factory(self, url, center):
        state = self

        class Bound:
            def families(self, ids):
                if state.fail:
                    raise psycopg.OperationalError('down')
                if center != state.center:
                    return {}
                return {str(i): dict(state.data[str(i)], id=str(i)) for i in ids if str(i) in state.data}

            def family(self, family_id):
                return self.families([family_id]).get(str(family_id))

            def enrollments(self, family_id):
                return []

            def all_families(self):
                if center != state.center:
                    return []
                return sorted((dict(v, id=k) for k, v in state.data.items()), key=lambda f: f['parent_name'])

            def students(self, ids):
                return {str(i): state.student_names[str(i)] for i in ids if str(i) in state.student_names}
        return Bound()


class FakeBilling:
    """Answers like services/billing. Records every request so tests can inspect tokens."""
    def __init__(self):
        self.responses = {}
        self.requests = []
        self.down = False

    def transport(self, url, headers):
        self.requests.append((url, headers))
        if self.down:
            raise OSError('connection refused')
        path = url.split('billing.test', 1)[1].split('?', 1)[0]
        return self.responses.get(path, (404, {'error': 'not found'}))


@pytest.fixture
def site():
    repo = MemoryStaff()
    family_id = str(uuid4())
    names = FakeNames(repo.center, {family_id: dict(parent_name='Nour Khoury', phone='+961 70 000 000', email=None)})
    billing = FakeBilling()
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-cookie-key', 'AUTH_REPOSITORY': repo,
                      'BILLING_URL': 'https://billing.test', 'BILLING_JWT_SECRET': SECRET,
                      'BILLING_TRANSPORT': billing.transport, 'OVERDUE_NAMES_FACTORY': names.factory})
    return app, repo, names, billing, family_id


def tc61_list(family_id):
    return {'as_of': '2026-10-11', 'message': None, 'families': [
        {'family_id': family_id, 'overdue': {'USD': '30'}, 'outstanding': {'USD': '70'},
         'overdue_installments': 1, 'oldest_overdue_due_date': '2026-10-10'}]}


def text(response):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', response.get_data(as_text=True)))


def verify(token):
    """Checks the website's token the way the Billing service will (HS256, shared secret)."""
    head, body, signature = token.split('.')
    expected = hmac.new(SECRET.encode(), f'{head}.{body}'.encode(), hashlib.sha256).digest()
    assert hmac.compare_digest(base64.urlsafe_b64encode(expected).rstrip(b'=').decode(), signature)
    return json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))


def test_tc_6_1_family_shows_usd_30_overdue(site):
    app, repo, names, billing, family_id = site
    billing.responses['/overdue-families'] = (200, tc61_list(family_id))
    client = app.test_client()
    signin(client, 'billing')
    page = client.get('/billing/overdue')
    assert page.status_code == 200
    body = text(page)
    assert 'Nour Khoury' in body and 'USD 30.00' in body and 'USD 70.00' in body
    assert '10/10/2026' in body and '11/10/2026' in body
    assert page.headers['Cache-Control'] == 'no-store'


def test_tc_6_2_no_overdue_balances(site):
    app, repo, names, billing, family_id = site
    billing.responses['/overdue-families'] = (200, {'as_of': '2026-10-09', 'families': [],
                                                    'message': 'No overdue balances'})
    client = app.test_client()
    signin(client, 'owner')
    body = text(client.get('/billing/overdue'))
    assert 'No overdue balances' in body and 'USD 30.00' not in body


def test_details_page_shows_balance_students_and_reminder_link(site):
    app, repo, names, billing, family_id = site
    student = str(uuid4())
    names.student_names[student] = 'Sara Khoury'
    billing.responses[f'/families/{family_id}/balance'] = (200, {
        'as_of': '2026-10-11', 'family_id': family_id,
        'currencies': {'USD': {'outstanding': '70', 'overdue': '30'}},
        'installments': [
            {'installment_id': str(uuid4()), 'enrollment_id': str(uuid4()), 'student_id': student, 'seq_no': 1,
             'currency': 'USD', 'amount': '60', 'due_date': '2026-10-10', 'allocated': '30', 'remaining': '30',
             'is_overdue': True},
            {'installment_id': str(uuid4()), 'enrollment_id': str(uuid4()), 'student_id': student, 'seq_no': 2,
             'currency': 'USD', 'amount': '40', 'due_date': '2026-10-25', 'allocated': '0', 'remaining': '40',
             'is_overdue': False}]})
    client = app.test_client()
    signin(client, 'billing')
    page = client.get(f'/billing/overdue/{family_id}')
    body = text(page)
    assert page.status_code == 200
    assert 'Nour Khoury' in body and 'Sara Khoury' in body
    assert 'USD 60.00' in body and 'USD 30.00' in body and 'USD 40.00' in body and 'Not yet due' in body
    assert f'/families/{family_id}/notices' in page.get_data(as_text=True)      # "Prepare a reminder"


def test_token_carries_session_center_and_mapped_role(site):
    app, repo, names, billing, family_id = site
    billing.responses['/overdue-families'] = (200, tc61_list(family_id))
    client = app.test_client()
    signin(client, 'billing')
    client.get('/billing/overdue?center_id=' + str(uuid4()))     # a browser claim is refused before Billing
    client.get('/billing/overdue')
    url, headers = billing.requests[-1]
    claims = verify(headers['Authorization'].split(' ', 1)[1])
    assert claims['center_id'] == str(repo.center)
    assert claims['role'] == 'billing' and claims['exp'] - claims['iat'] <= 60
    assert 'center_id' not in url


@pytest.mark.parametrize('problem', ['down', 'error', 'not_configured'])
def test_billing_unavailable_shows_no_figures(site, problem):
    app, repo, names, billing, family_id = site
    billing.responses['/overdue-families'] = (200, tc61_list(family_id))
    if problem == 'down':
        billing.down = True
    elif problem == 'error':
        billing.responses['/overdue-families'] = (500, None)
    else:
        app.config['BILLING_URL'] = ''
    client = app.test_client()
    signin(client, 'billing')
    page = client.get('/billing/overdue')
    assert page.status_code == 503
    assert 'Billing information unavailable' in text(page) and 'USD' not in text(page)


def test_roles(site):
    app, repo, names, billing, family_id = site
    billing.responses['/overdue-families'] = (200, tc61_list(family_id))
    client = app.test_client()
    assert client.get('/billing/overdue').status_code == 302          # not signed in -> sign-in page
    signin(client, 'attendance')
    assert client.get('/billing/overdue').status_code == 403
    assert billing.requests == []                                      # Billing was never asked


def test_other_center_family_is_not_found_and_billing_not_asked(site):
    app, repo, names, billing, family_id = site
    client = app.test_client()
    signin(client, 'billing')
    assert client.get(f'/billing/overdue/{uuid4()}').status_code == 404
    assert billing.requests == []


def test_family_unknown_to_this_center_is_listed_without_a_link(site):
    app, repo, names, billing, family_id = site
    stranger = str(uuid4())
    billing.responses['/overdue-families'] = (200, tc61_list(stranger))
    client = app.test_client()
    signin(client, 'billing')
    page = client.get('/billing/overdue')
    assert 'Family not found in this center' in text(page)
    assert f'/billing/overdue/{stranger}' not in page.get_data(as_text=True)


def test_arabic_page_is_right_to_left_and_translated(site):
    app, repo, names, billing, family_id = site
    billing.responses['/overdue-families'] = (200, tc61_list(family_id))
    client = app.test_client()
    signin(client, 'billing')
    page = client.get('/billing/overdue?lang=ar').get_data(as_text=True)
    assert 'dir="rtl"' in page and 'العائلات المتأخرة في الدفع' in page and 'USD 30.00' in page


def test_translation_files_complete_and_separate():
    keys = {code: set(text) for code, text in OVERDUE.items()}
    assert keys['en'] == keys['fr'] == keys['ar']
    for code, (shared, billing) in PARTS.items():
        assert not keys[code] & (set(shared) | set(billing)), 'overdue_*.py repeats a shared or billing key'
        assert set(CATALOGS[code]) >= keys[code]


def test_service_token_is_short_lived():
    staff = dict(id=uuid4(), center_id=uuid4(), access_role='owner_manager')
    claims = verify(service_token(staff, SECRET, now=1_000_000))
    assert claims == dict(claims, role='manager', iat=1_000_000, exp=1_000_060, iss='tutordesk-web')


# ----- The "Billing" page (family balances) reads Billing once BILLING_URL is configured

def test_billing_page_reads_billing_service(site):
    app, repo, names, billing, family_id = site
    unbilled = str(uuid4())
    names.data[unbilled] = dict(parent_name='Zeina Aoun', phone=None, email=None)
    billing.responses['/family-balances'] = (200, {'as_of': '2026-10-11', 'families': [
        {'family_id': family_id, 'currencies': {'USD': {'outstanding': '70', 'overdue': '30'},
                                                'LBP': {'outstanding': '1000000', 'overdue': '0'}}}]})
    client = app.test_client()
    signin(client, 'billing')
    page = client.get('/billing')
    assert page.status_code == 200
    body = text(page)
    assert 'Nour Khoury 70.00 1000000 30.00 0' in body          # USD owed, LBP owed, USD overdue, LBP overdue
    assert 'Zeina Aoun 0.00 0 0.00 0' in body                    # a family with nothing billed shows zero
    assert 'Overdue families' in body                           # link to the TD-24 list
    assert any('/family-balances' in url for url, _ in billing.requests)


def test_billing_family_details_read_billing_service(site):
    app, repo, names, billing, family_id = site
    billing.responses[f'/families/{family_id}/balance'] = (200, {
        'as_of': '2026-10-11', 'family_id': family_id, 'currencies': {'USD': {'outstanding': '70', 'overdue': '30'}},
        'installments': [{'installment_id': str(uuid4()), 'enrollment_id': str(uuid4()), 'student_id': str(uuid4()),
                          'seq_no': 1, 'currency': 'USD', 'amount': '60', 'due_date': '2026-10-10',
                          'allocated': '30', 'remaining': '30', 'is_overdue': True}]})
    client = app.test_client()
    signin(client, 'owner')
    page = client.get(f'/billing/families/{family_id}')
    assert page.status_code == 200 and 'USD 70.00' in text(page) and 'Back to family balances' in text(page)
    assert client.get(f'/billing/families/{uuid4()}').status_code == 404


def test_billing_page_unavailable_never_falls_back_to_old_figures(site):
    app, repo, names, billing, family_id = site
    billing.down = True
    client = app.test_client()
    signin(client, 'billing')
    page = client.get('/billing')
    assert page.status_code == 503 and 'Billing information unavailable' in text(page)


def test_billing_page_without_billing_service_is_unchanged(site):
    """No BILLING_URL: TD-5's page keeps reading the website's own tables (its own tests cover it)."""
    app, repo, names, billing, family_id = site
    app.config['BILLING_URL'] = ''
    from tutordesk_app import overdue_routes
    with app.test_request_context():
        assert overdue_routes.billing_service_on() is False


# --------------------------------------------------------------------------- Part 2: the real Billing service

def load_billing_service():
    """Import services/billing/app under its own name, so it never mixes with the website's modules."""
    folder = ROOT / 'services' / 'billing' / 'app'
    spec = importlib.util.spec_from_file_location('billing_service_app', folder / '__init__.py',
                                                  submodule_search_locations=[str(folder)])
    module = importlib.util.module_from_spec(spec)
    sys.modules['billing_service_app'] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def stack(monkeypatch):
    url = os.getenv('DATABASE_URL')
    jwt = pytest.importorskip('jwt')
    if not url:
        pytest.skip('Requires real PostgreSQL with the website migrations.')
    schema = 'billing_td24_test'
    monkeypatch.setenv('BILLING_DB_SCHEMA', schema)      # Billing in its own schema, as on Render
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
        conn.execute(f'CREATE SCHEMA {schema}')
    with psycopg.connect(url, autocommit=True, options=f'-c search_path={schema},public') as conn:
        for path in sorted((ROOT / 'services' / 'billing' / 'migrations').glob('*.sql')):
            with conn.transaction():
                conn.execute(path.read_text(encoding='utf-8'))
    billing = load_billing_service().create_app(database_url=url, jwt_secret=SECRET).test_client()

    repo = MemoryStaff()
    family, student = uuid4(), uuid4()
    with psycopg.connect(url) as conn:
        conn.execute('INSERT INTO centers (id, name) VALUES (%s, %s)', (repo.center, 'TD-24 test center'))
        conn.execute('''INSERT INTO families (id, center_id, parent_name, phone, preferred_language)
                        VALUES (%s, %s, 'Nour Khoury', '+961 70 000 000', 'fr')''', (family, repo.center))
        conn.execute('''INSERT INTO students (id, center_id, family_id, first_name, last_name)
                        VALUES (%s, %s, %s, 'Sara', 'Khoury')''', (student, repo.center, family))

    def transport(full_url, headers, method='GET', body=None):
        path = full_url.split('billing.test', 1)[1]
        response = billing.post(path, headers=headers, json=body) if method == 'POST' else billing.get(path, headers=headers)
        return response.status_code, response.get_json()

    site = create_app({'TESTING': True, 'SECRET_KEY': 'test-cookie-key', 'AUTH_REPOSITORY': repo,
                       'DATABASE_URL': url, 'BILLING_URL': 'https://billing.test',
                       'BILLING_JWT_SECRET': SECRET, 'BILLING_TRANSPORT': transport})

    def as_staff(role):
        now = int(time.time())
        return {'Authorization': 'Bearer ' + jwt.encode(
            {'sub': 'test', 'center_id': str(repo.center), 'role': role, 'iat': now, 'exp': now + 300},
            SECRET, algorithm='HS256')}

    yield dict(site=site, billing=billing, family=family, student=student, as_staff=as_staff)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
        conn.execute('DELETE FROM students WHERE center_id = %s', (repo.center,))
        conn.execute('DELETE FROM families WHERE center_id = %s', (repo.center,))
        conn.execute('DELETE FROM centers WHERE id = %s', (repo.center,))


def test_end_to_end_tc_6_2_then_tc_6_1_then_nf_7(stack):
    billing, as_staff, family = stack['billing'], stack['as_staff'], str(stack['family'])
    site = stack['site'].test_client()
    signin(site, 'billing')

    # TC-6.2: nothing registered or due yet
    assert 'No overdue balances' in text(site.get('/billing/overdue'))

    # TC-6.1 data: USD 60 due yesterday + USD 40 due in 14 days (Beirut dates), USD 30 paid by Whish
    today = date.today()
    enrollment = str(uuid4())
    assert billing.post('/enrollments', headers=as_staff('manager'), json={
        'enrollment_id': enrollment, 'family_id': family, 'student_id': str(stack['student']),
        'currency': 'USD', 'tuition_amount': '100'}).status_code == 201
    assert billing.post('/tuition-plans', headers=as_staff('billing'), json={
        'enrollment_id': enrollment, 'currency': 'USD', 'agreed_amount': '100',
        'period_start': str(today - timedelta(days=30)), 'period_end': str(today + timedelta(days=30)),
        'installments': [{'amount': '60', 'currency': 'USD', 'due_date': str(today - timedelta(days=2))},
                         {'amount': '40', 'currency': 'USD', 'due_date': str(today + timedelta(days=14))}]}
    ).status_code == 201
    first = billing.get(f'/families/{family}/balance', headers=as_staff('billing')).get_json()['installments'][0]

    def pay(amount):
        r = billing.post('/payments', headers=as_staff('billing'), json={
            'submission_id': str(uuid4()), 'family_id': family, 'amount': amount, 'currency': 'USD',
            'channel': 'whish', 'received_on': str(today - timedelta(days=2)),
            'allocations': [{'installment_id': first['installment_id'], 'amount': amount}]})
        assert r.status_code == 201, r.get_json()

    pay('30')
    page = text(site.get('/billing/overdue'))
    assert 'Nour Khoury' in page and 'USD 30.00' in page and 'USD 70.00' in page
    details = text(site.get(f'/billing/overdue/{family}'))
    assert 'Sara Khoury' in details and 'USD 60.00' in details and 'USD 40.00' in details

    # Sandro's fee statement (TD-21) shows the same figures, now from Billing
    statement = text(site.get(f'/families/{family}/statement'))
    assert 'USD 60.00' in statement and 'USD 40.00' in statement and 'USD 70.00' in statement and 'Sara Khoury' in statement

    # Sandro's fee notice (TD-29), in the family's language (French), from the same Billing figures
    notice = text(site.get(f'/families/{family}/notices/new/fee'))
    assert 'USD 70.00' in notice and 'USD 30.00' in notice

    # The Billing page shows the same figures (USD owed 70.00, USD overdue 30.00)
    assert 'Nour Khoury 70.00 0 30.00 0' in text(site.get('/billing'))

    # NF-7: the payment for the rest shows on the very next refresh, well within 5 seconds
    started = time.monotonic()
    pay('30')
    refreshed = text(site.get('/billing/overdue'))
    assert time.monotonic() - started < 5
    assert 'No overdue balances' in refreshed


def test_statement_and_notice_when_billing_is_down(stack):
    """TC-6.4: Billing unreachable -> Unavailable, no figures, never the old tables' numbers."""
    def down(url, headers):
        raise OSError('connection refused')
    stack['site'].config['BILLING_TRANSPORT'] = down
    site = stack['site'].test_client()
    signin(site, 'billing')
    family = stack['family']
    statement = site.get(f'/families/{family}/statement')
    assert statement.status_code == 503 and 'USD' not in text(statement)
    notice = site.get(f'/families/{family}/notices/new/fee')
    assert notice.status_code == 503 and 'Billing information unavailable' in text(notice)


def test_statement_and_notice_use_billing_only_when_configured(site):
    app, *_ = site
    from tutordesk_app import notice_routes, statement_routes
    from tutordesk_app.billing_stores import BillingNoticeStore, BillingStatementStore
    from tutordesk_app.notice_store import NoticeStore
    from tutordesk_app.statement_store import StatementStore
    with app.test_request_context():
        from flask import g
        g.staff = {'center_id': uuid4()}
        app.config['DATABASE_URL'] = 'postgresql://unused'
        assert isinstance(statement_routes.statement_store(), BillingStatementStore)
        assert isinstance(notice_routes.notice_store(), BillingNoticeStore)
        app.config['BILLING_URL'] = ''
        assert type(statement_routes.statement_store()) is StatementStore
        assert type(notice_routes.notice_store()) is NoticeStore
