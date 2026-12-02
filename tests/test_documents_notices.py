"""Sandro's notice pages (TD-29) with the notice log in the Documents service.

The website, the real Billing service and the real Documents service, each service in
its own schema of one PostgreSQL database, exactly as on Render. The network between
them is replaced by in-process calls. Needs DATABASE_URL with the website migrations.
"""
import importlib.util
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest

from tutordesk_app import create_app
from test_auth import MemoryStaff, csrf, signin

SECRET = 'test-documents-secret-0123456789abcdef01'
ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = {'billing': 'billing_td29_test', 'documents': 'documents_td29_test'}


def load_service(name):
    """Import services/<name>/app under its own module name, so the services never mix."""
    folder = ROOT / 'services' / name / 'app'
    spec = importlib.util.spec_from_file_location(f'{name}_service_app', folder / '__init__.py',
                                                  submodule_search_locations=[str(folder)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[f'{name}_service_app'] = module
    spec.loader.exec_module(module)
    return module


def fresh_schema(url, service):
    schema = SCHEMAS[service]
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
        conn.execute(f'CREATE SCHEMA {schema}')
    with psycopg.connect(url, autocommit=True, options=f'-c search_path={schema},public') as conn:
        for path in sorted((ROOT / 'services' / service / 'migrations').glob('*.sql')):
            with conn.transaction():
                conn.execute(path.read_text(encoding='utf-8'))


@pytest.fixture
def stack(monkeypatch):
    url = os.getenv('DATABASE_URL')
    jwt = pytest.importorskip('jwt')
    if not url:
        pytest.skip('Requires real PostgreSQL with the website migrations.')
    monkeypatch.setenv('BILLING_DB_SCHEMA', SCHEMAS['billing'])
    monkeypatch.setenv('DOCUMENTS_DB_SCHEMA', SCHEMAS['documents'])
    for service in SCHEMAS:
        fresh_schema(url, service)
    services = {name: load_service(name).create_app(database_url=url, jwt_secret=SECRET).test_client()
                for name in SCHEMAS}

    repo = MemoryStaff()
    family, student = uuid4(), uuid4()
    with psycopg.connect(url) as conn:
        conn.execute('INSERT INTO centers (id, name) VALUES (%s, %s)', (repo.center, 'Centre Cèdre'))
        conn.execute('''INSERT INTO families (id, center_id, parent_name, phone, preferred_language)
                        VALUES (%s, %s, 'Nour Khoury', '+961 70 000 000', 'fr')''', (family, repo.center))
        conn.execute('''INSERT INTO students (id, center_id, family_id, first_name, last_name)
                        VALUES (%s, %s, %s, 'Sara', 'Khoury')''', (student, repo.center, family))

    calls = []

    def transport(full_url, headers, method='GET', body=None):
        host, path = full_url.split('://', 1)[1].split('/', 1)
        calls.append((host, method, '/' + path))
        client = services[host.split('.')[0]]
        response = client.post('/' + path, headers=headers, json=body) if method == 'POST' \
            else client.get('/' + path, headers=headers)
        return response.status_code, response.get_json()

    site = create_app({'TESTING': True, 'SECRET_KEY': 'test-cookie-key', 'AUTH_REPOSITORY': repo,
                       'DATABASE_URL': url, 'BILLING_JWT_SECRET': SECRET,
                       'BILLING_URL': 'https://billing.test', 'BILLING_TRANSPORT': transport,
                       'DOCUMENTS_URL': 'https://documents.test', 'DOCUMENTS_TRANSPORT': transport})

    # Billing: a plan with USD 100.00 due last week, so the family owes 100.00, all overdue.
    now = int(time.time())
    token = {'Authorization': 'Bearer ' + jwt.encode({'sub': str(uuid4()), 'center_id': str(repo.center),
                                                      'role': 'manager', 'iat': now, 'exp': now + 300},
                                                     SECRET, algorithm='HS256')}
    enrollment = str(uuid4())
    assert services['billing'].post('/enrollments', headers=token, json={
        'enrollment_id': enrollment, 'family_id': str(family), 'student_id': str(student),
        'currency': 'USD', 'tuition_amount': '100.00'}).status_code == 201
    due = date.today() - timedelta(days=7)
    assert services['billing'].post('/tuition-plans', headers=token, json={
        'enrollment_id': enrollment, 'currency': 'USD', 'agreed_amount': '100.00',
        'period_start': (due - timedelta(days=1)).isoformat(), 'period_end': (due + timedelta(days=30)).isoformat(),
        'installments': [{'amount': '100.00', 'currency': 'USD', 'due_date': due.isoformat()}]}).status_code == 201

    yield dict(site=site, family=family, url=url, calls=calls, repo=repo)
    with psycopg.connect(url, autocommit=True) as conn:
        for schema in SCHEMAS.values():
            conn.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
        conn.execute('DELETE FROM parent_notices WHERE center_id = %s', (repo.center,))
        conn.execute('DELETE FROM students WHERE center_id = %s', (repo.center,))
        conn.execute('DELETE FROM families WHERE center_id = %s', (repo.center,))
        conn.execute('DELETE FROM centers WHERE id = %s', (repo.center,))


def rows(url, schema, family):
    with psycopg.connect(url) as conn:
        return conn.execute(f'''SELECT kind::text, language::text, status::text, recipient_phone, sent_by
                                  FROM {schema}.parent_notices WHERE family_id = %s''', (family,)).fetchall()


def test_fee_notice_saved_and_sent_through_the_documents_service(stack):
    site, family, url = stack['site'].test_client(), stack['family'], stack['url']
    signin(site, 'billing')
    page_url = f'/families/{family}/notices/new/fee'
    page = site.get(page_url)
    assert page.status_code == 200
    text = page.data.decode()
    assert 'Bonjour Nour Khoury' in text and 'USD 100.00 restant dû, dont USD 100.00 en retard' in text  # from Billing
    body = text.split('name="body"', 1)[1].split('>', 1)[1].split('</textarea>', 1)[0].replace('&#39;', "'")

    saved = site.post(page_url, data={'csrf': csrf(site, page_url), 'body': body})
    assert saved.status_code == 302
    notice_id = saved.headers['Location'].split('/notices/')[1].split('?')[0]

    # The notice lives in the Documents service's own table, not the website's.
    assert rows(url, SCHEMAS['documents'], family) == [('fee', 'fr', 'draft', '+961 70 000 000', None)]
    assert rows(url, 'public', family) == []
    assert ('documents.test', 'POST', f'/families/{family}/notices') in stack['calls']

    detail = site.get(saved.headers['Location'])
    assert detail.status_code == 200 and 'USD 100.00 restant dû' in detail.data.decode()
    listed = site.get(f'/families/{family}/notices')
    assert listed.status_code == 200 and notice_id in listed.data.decode()
    # Shown as the center's date (Beirut), which differs from the server's UTC date around midnight.
    assert datetime.now(ZoneInfo('Asia/Beirut')).strftime('%d/%m/%Y') in listed.data.decode()

    sent = site.post(f'/families/{family}/notices/{notice_id}/sent', data={'csrf': csrf(site, saved.headers['Location'])})
    assert sent.status_code == 302 and 'done=sent' in sent.headers['Location']
    status = rows(url, SCHEMAS['documents'], family)[0]
    assert status[2] == 'sent' and str(status[4]) == str(stack['repo'].users['billing']['id'])
    again = site.post(f'/families/{family}/notices/{notice_id}/sent', data={'csrf': csrf(site, saved.headers['Location'])})
    assert 'done=already' in again.headers['Location']


def test_unknown_notice_is_not_found(stack):
    site = stack['site'].test_client()
    signin(site, 'owner')
    assert site.get(f"/families/{stack['family']}/notices/{uuid4()}").status_code == 404


def test_documents_down_shows_unavailable_and_no_notices(stack):
    def down(*_args, **_kwargs):
        raise OSError('connection refused')
    stack['site'].config['DOCUMENTS_TRANSPORT'] = down
    site = stack['site'].test_client()
    signin(site, 'owner')
    page = site.get(f"/families/{stack['family']}/notices")
    assert page.status_code == 503


def test_without_documents_url_the_website_keeps_its_own_notices(stack):
    from tutordesk_app import notice_routes
    from tutordesk_app.billing_stores import BillingNoticeStore
    app = stack['site']
    app.config['DOCUMENTS_URL'] = ''
    with app.test_request_context():
        from flask import g
        g.staff = {'center_id': stack['repo'].center}
        assert type(notice_routes.notice_store()) is BillingNoticeStore
