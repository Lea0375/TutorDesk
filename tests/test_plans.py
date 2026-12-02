"""Tuition plan page: TD-11 (FR-8, FR-9, EX-4.1-4.2) and TD-25 (FR-9, EX-4.3, TC-4.4).

Runs the website against the real Billing service (services/billing) and PostgreSQL,
Billing in its own schema as on Render. Needs DATABASE_URL (website migrations
applied) and PyJWT; skipped otherwise. The fixture comes from test_overdue.py.
"""
import re
from datetime import date, timedelta
from uuid import uuid4

import psycopg
import pytest

from tutordesk_app.translations import CATALOGS, OVERDUE, PARTS, PLAN
from test_auth import signin
from test_overdue import stack  # noqa: F401  (pytest fixture: website + real Billing service)


def text(response):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', response.get_data(as_text=True)))


@pytest.fixture
def enrolled(stack):  # noqa: F811
    """Sara Khoury confirmed in Math GS for USD 100, known to the website only."""
    import os
    enrollment, klass = uuid4(), uuid4()
    with psycopg.connect(os.environ['DATABASE_URL']) as conn:
        center = conn.execute('SELECT center_id FROM families WHERE id = %s', (stack['family'],)).fetchone()[0]
        conn.execute('''INSERT INTO classes (id, center_id, name, max_enrollment, weekday, start_time, end_time, start_date)
                        VALUES (%s, %s, 'Math GS', 20, 2, '16:00', '17:30', current_date)''', (klass, center))
        conn.execute('''INSERT INTO enrollments (id, center_id, class_id, student_id, tuition_currency, tuition_amount)
                        VALUES (%s, %s, %s, %s, 'USD', 100)''', (enrollment, center, klass, stack['student']))
    yield dict(stack, enrollment=enrollment)
    with psycopg.connect(os.environ['DATABASE_URL']) as conn:
        conn.execute('DELETE FROM enrollments WHERE id = %s', (enrollment,))
        conn.execute('DELETE FROM classes WHERE id = %s', (klass,))


def form(site, url, rows, agreed='100', start=None, end=None):
    """The form as a browser would send it, with the page's own security token."""
    page = site.get(url).get_data(as_text=True)
    token = re.search(r'name="csrf" value="([^"]*)"', page)
    today = date.today()
    data = {'agreed_amount': agreed, 'period_start': start or str(today.replace(day=1)),
            'period_end': end or str(today + timedelta(days=40)), 'rows': '6'}
    for n, (amount, due) in enumerate(rows):
        data[f'amount_{n}'], data[f'due_date_{n}'] = amount, due
    data['csrf'] = token.group(1) if token else ''
    return data


def test_tc_4_1_save_plan_then_change_it_while_unpaid(enrolled):
    site = enrolled['site'].test_client()
    signin(site, 'billing')
    url = f"/billing/enrollments/{enrolled['enrollment']}/plan"
    page = site.get(url)
    assert page.status_code == 200 and 'Sara Khoury' in text(page) and 'USD 100.00' in text(page)
    today = date.today()
    saved = site.post(url, data=form(site, url, [('60', str(today - timedelta(days=2))), ('40', str(today + timedelta(days=14)))]))
    assert saved.status_code == 302 and 'saved=1' in saved.headers['Location']
    shown = text(site.get(url + '?saved=1'))
    assert 'Tuition plan saved.' in shown and 'value="60"' in site.get(url).get_data(as_text=True)
    # unpaid: still open, and can be changed
    again = site.post(url, data=form(site, url, [('50', str(today)), ('50', str(today + timedelta(days=10)))]))
    assert again.status_code == 302
    assert 'value="50"' in site.get(url).get_data(as_text=True)


def test_tc_4_2_total_must_equal_agreed_fee(enrolled):
    site = enrolled['site'].test_client()
    signin(site, 'billing')
    url = f"/billing/enrollments/{enrolled['enrollment']}/plan"
    today = date.today()
    for amounts, words in ((('60', '30'), 'USD 10.00 short'), (('60', '50'), 'USD 10.00 over')):
        r = site.post(url, data=form(site, url, [(amounts[0], str(today)), (amounts[1], str(today + timedelta(days=9)))]))
        assert r.status_code == 422 and words in text(r) and 'The plan was not saved' in text(r)
    assert "value=\"100\"" in site.get(url).get_data(as_text=True)      # nothing was saved: still the default


def test_tc_4_3_field_named_next_to_the_wrong_installment(enrolled):
    site = enrolled['site'].test_client()
    signin(site, 'billing')
    url = f"/billing/enrollments/{enrolled['enrollment']}/plan"
    today = date.today()
    r = site.post(url, data=form(site, url, [('100', str(today)), ('0', str(today + timedelta(days=5))), ('', '')]))
    body = r.get_data(as_text=True)
    assert r.status_code == 422
    assert 'Enter an amount greater than 0.' in body
    row2 = body.split('name="amount_1"', 1)[1].split('name="amount_2"', 1)[0]
    assert 'aria-invalid="true"' in row2 and 'greater than 0' in row2     # the error sits on row 2
    r = site.post(url, data=form(site, url, [('100', '')]))
    assert 'This field is required.' in text(r)                          # missing due date


def test_tc_4_4_paid_plan_locked_message_and_allocation_shown(enrolled):
    site = enrolled['site'].test_client()
    signin(site, 'billing')
    url = f"/billing/enrollments/{enrolled['enrollment']}/plan"
    today = date.today()
    assert site.post(url, data=form(site, url, [('60', str(today - timedelta(days=2))),
                                           ('40', str(today + timedelta(days=14)))])).status_code == 302
    stale_form = form(site, url, [('100', str(today))])          # Maya had the form open before the payment arrived

    billing, family = enrolled['billing'], str(enrolled['family'])
    first = billing.get(f"/enrollments/{enrolled['enrollment']}/plans",
                        headers=enrolled['as_staff']('billing')).get_json()['plans'][0]['installments'][0]
    assert billing.post('/payments', headers=enrolled['as_staff']('billing'), json={
        'submission_id': str(uuid4()), 'family_id': family, 'amount': '30', 'currency': 'USD',
        'channel': 'whish', 'received_on': str(today - timedelta(days=2)), 'reference': 'WH-1',
        'allocations': [{'installment_id': first['installment_id'], 'amount': '30'}]}).status_code == 201

    page = site.get(url)
    body = text(page)
    assert 'This plan is locked' in body and 'adjustment policy' in body
    assert 'Whish' in body and 'USD 30.00' in body and 'WH-1' in body           # EX-4.3: existing allocation shown
    assert 'name="amount_0"' not in page.get_data(as_text=True)                 # no editing form

    refused = site.post(url, data=stale_form)
    body = text(refused)
    assert refused.status_code == 409
    assert 'adjustment policy' in body and 'were not saved' in body and 'USD 30.00' in body
    plan = billing.get(f"/enrollments/{enrolled['enrollment']}/plans",
                       headers=enrolled['as_staff']('billing')).get_json()['plans'][0]
    assert [(i['amount'], i['allocated']) for i in plan['installments']] == [('60', '30'), ('40', '0')]


def test_roles_centers_and_billing_down(enrolled):
    site = enrolled['site'].test_client()
    url = f"/billing/enrollments/{enrolled['enrollment']}/plan"
    assert site.get(url).status_code == 302                        # sign-in first
    signin(site, 'attendance')
    assert site.get(url).status_code == 403
    site = enrolled['site'].test_client()
    signin(site, 'owner')
    assert site.get(f'/billing/enrollments/{uuid4()}/plan').status_code == 404

    def down(*args):
        raise OSError('connection refused')
    enrolled['site'].config['BILLING_TRANSPORT'] = down
    r = site.get(url)
    assert r.status_code == 503 and 'Billing information unavailable' in text(r)


def test_family_details_link_to_tuition_plans(enrolled):
    site = enrolled['site'].test_client()
    signin(site, 'billing')
    page = site.get(f"/billing/families/{enrolled['family']}").get_data(as_text=True)
    assert f"/billing/enrollments/{enrolled['enrollment']}/plan" in page and 'Math GS' in page


def test_arabic_plan_page(enrolled):
    site = enrolled['site'].test_client()
    signin(site, 'billing')
    page = site.get(f"/billing/enrollments/{enrolled['enrollment']}/plan?lang=ar").get_data(as_text=True)
    assert 'dir="rtl"' in page and 'خطة الدفع' in page


def test_plan_translations_complete_and_separate():
    keys = {code: set(values) for code, values in PLAN.items()}
    assert keys['en'] == keys['fr'] == keys['ar']
    for code, (shared, billing) in PARTS.items():
        assert not keys[code] & (set(shared) | set(billing) | set(OVERDUE[code]))
        assert set(CATALOGS[code]) >= keys[code]
