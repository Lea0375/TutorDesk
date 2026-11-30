"""TD-21 / TD-28 against real PostgreSQL (migrations 001+). Runs in CI where DATABASE_URL is set."""
import os
import re
import pytest
from tutordesk_app import create_app
from tutordesk_app.statement_store import StatementStore
from billing_fixtures import add_lbp_installment, cleanup, make_center, staff_repo
from test_auth import signin

pytestmark = pytest.mark.skipif(not os.getenv('DATABASE_URL'), reason='Requires real PostgreSQL with the team migrations.')


@pytest.fixture
def centers():
    url = os.environ['DATABASE_URL']
    repo = staff_repo(url)
    made = []
    try:
        a = make_center(repo, 'A'); made.append(a['center'])
        b = make_center(repo, 'B'); made.append(b['center'])
        app = create_app({'TESTING': True, 'SECRET_KEY': 'test-cookie-key', 'AUTH_REPOSITORY': repo})
        yield app, repo, url, a, b
    finally:
        cleanup(repo, made)


def section(text, currency):
    return re.search(rf'<tr data-currency="{currency}">(.*?)</tr>', text, re.S).group(1)


def test_tc61_statement_from_postgres(centers):
    app, _, _, a, _ = centers
    client = app.test_client()
    signin(client, a['username'])
    page = client.get(f'/families/{a["family"]}/statement?language=en')
    assert page.status_code == 200
    text = page.data.decode()
    assert text.count('data-installment=') == 2
    assert f'data-installment="{a["first"]}"' in text and f'data-installment="{a["second"]}"' in text
    assert 'Whish' in text and 'WH-7731' in text and 'USD 30.00' in text
    assert re.findall(r'USD [\d,.]+', section(text, 'USD')) == \
        ['USD 100.00', 'USD 30.00', 'USD 70.00', 'USD 0.00', 'USD 70.00', 'USD 30.00']


def test_tc63_usd_and_lbp_kept_apart_from_postgres(centers):
    app, repo, url, a, _ = centers
    add_lbp_installment(repo, a)
    data = StatementStore(url, a['center']).statement_data(a['family'], *_period(url, a))
    assert {row['currency'] for row in data['installments']} == {'USD', 'LBP'}
    client = app.test_client()
    signin(client, a['username'])
    text = client.get(f'/families/{a["family"]}/statement?language=fr').data.decode()
    assert re.findall(r'data-currency="(\w+)"', text) == ['USD', 'LBP']
    assert 'LBP 1,000,000' in section(text, 'LBP') and 'USD' not in section(text, 'LBP')
    assert 'LBP' not in section(text, 'USD')


def test_earlier_unpaid_shows_when_period_starts_later(centers):
    app, _, _, a, _ = centers
    client = app.test_client()
    signin(client, a['username'])
    from datetime import date, timedelta
    start = date.today() + timedelta(days=5)
    text = client.get(f'/families/{a["family"]}/statement?language=en&from={start}&to={start + timedelta(days=30)}').data.decode()
    usd = section(text, 'USD')
    assert re.findall(r'USD [\d,.]+', usd) == ['USD 40.00', 'USD 0.00', 'USD 40.00', 'USD 30.00', 'USD 70.00', 'USD 30.00']


def test_other_center_statement_is_not_found(centers):
    app, _, url, a, b = centers
    client = app.test_client()
    signin(client, a['username'])
    assert client.get(f'/families/{b["family"]}/statement').status_code == 404
    assert StatementStore(url, a['center']).statement_data(b['family'], *_period(url, a)) is None


def test_tc64_unreachable_database_shows_unavailable(centers):
    app, _, _, a, _ = centers
    client = app.test_client()
    signin(client, a['username'])
    app.config['DATABASE_URL'] = 'postgresql://nobody@127.0.0.1:1/none?connect_timeout=1'
    page = client.get(f'/families/{a["family"]}/statement?language=en')
    assert page.status_code in (503,)
    assert b'Statement unavailable' in page.data and b'USD' not in page.data


def _period(url, ids):
    today = StatementStore(url, ids['center']).center_today()['today']
    from tutordesk_app.statement import default_period
    return default_period(today)
