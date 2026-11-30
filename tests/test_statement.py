"""TD-21 fee statement and TD-28 statement in three languages, printable.

TD-21 AC1 (TC-6.1): both installments and the payment appear with correct remaining amounts.
TD-21 AC2 (TC-6.3): USD 20 and LBP 1,000,000 outstanding -> separate subtotals, no converted total.
TD-28 AC1 (TN-5):  every language, long names, mixed currencies -> complete text, Arabic RTL, numbers unchanged.
TD-28 AC2 (TC-6.4): billing data cannot be loaded -> Unavailable, no old statement shown.
"""
import re
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4
import psycopg
import pytest
from tutordesk_app import create_app, i18n
from tutordesk_app.statement import build_statement, default_period, format_money, parse_period
from test_auth import MemoryStaff, signin
from test_family_profile import FakeFamilies

TODAY = date(2026, 10, 11)


def tc61(family_id, today=TODAY):
    """TC-6.1: USD 100 plan = USD 60 due yesterday + USD 40 due in 14 days; USD 30 Whish allocated to the first."""
    first, second = uuid4(), uuid4()
    installments = [
        dict(installment_id=first, currency='USD', amount=Decimal('60.00'), due_date=today - timedelta(days=1),
             allocated=Decimal('30.00'), remaining=Decimal('30.00'), is_overdue=True, seq_no=1,
             student='Sara K', class_name='Math GS'),
        dict(installment_id=second, currency='USD', amount=Decimal('40.00'), due_date=today + timedelta(days=14),
             allocated=Decimal('0'), remaining=Decimal('40.00'), is_overdue=False, seq_no=2,
             student='Sara K', class_name='Math GS'),
    ]
    allocations = [dict(installment_id=first, currency='USD', amount=Decimal('30.00'),
                        received_on=date(2026, 10, 10), channel='whish', reference='WH-7731')]
    return installments, allocations


def mixed(family_id, today=TODAY):
    """TC-6.3: USD 20 and LBP 1,000,000 outstanding, with very long names."""
    long_name = 'Alexandre-Emmanuel Abi Nader El Khoury Saint-Exupéry'
    long_class = 'Mathématiques avancées – Baccalauréat Sciences Générales, groupe du mardi soir'
    return [
        dict(installment_id=uuid4(), currency='USD', amount=Decimal('20.00'), due_date=today, allocated=Decimal('0'),
             remaining=Decimal('20.00'), is_overdue=False, seq_no=1, student=long_name, class_name=long_class),
        dict(installment_id=uuid4(), currency='LBP', amount=Decimal('1000000'), due_date=today + timedelta(days=3),
             allocated=Decimal('0'), remaining=Decimal('1000000'), is_overdue=False, seq_no=1,
             student=long_name, class_name='اللغة العربية – صف البكالوريا'),
    ], []


class FakeStatements:
    def __init__(self, families):
        self.families = families          # FakeFamilies: shares families across stores
        self.data = {}                    # family_id -> (installments, allocations, earlier)
        self.fail = False
        self.calls = []

    def factory(self, url, center):
        state = self

        class Bound:
            def center_today(self):
                if state.fail:
                    raise psycopg.OperationalError('database unavailable')
                return dict(name='مركز النجاح – Beirut', timezone='Asia/Beirut', today=TODAY)

            def statement_data(self, family_id, start, end):
                state.calls.append((center, family_id, start, end))
                if state.fail:
                    raise psycopg.OperationalError('database unavailable')
                family = next((f for f in state.families.families
                               if f['id'] == family_id and f['center_id'] == center), None)
                if family is None:
                    return None
                installments, allocations, earlier = state.data.get(family_id, ([], [], []))
                return dict(family={k: family[k] for k in ('id', 'parent_name', 'phone', 'email', 'preferred_language')},
                            installments=[i for i in installments if start <= i['due_date'] <= end],
                            allocations=allocations, earlier=earlier)
        return Bound()


@pytest.fixture
def setup():
    auth = MemoryStaff()
    families = FakeFamilies(auth.center, uuid4())
    statements = FakeStatements(families)
    app = create_app({'TESTING': True, 'AUTH_REPOSITORY': auth, 'FAMILY_STORE_FACTORY': families.factory,
                      'STATEMENT_STORE_FACTORY': statements.factory})
    return app, families, statements


def html_tag(page):
    return re.search(rb'<html[^>]*>', page.data).group(0)


def subtotal_rows(page):
    return re.findall(rb'<tr data-currency="(\w+)">', page.data)


# ---------- TD-21 AC1: TC-6.1

def test_tc61_both_installments_and_the_payment_with_correct_remaining(setup):
    app, families, statements = setup
    nour = families.family('Rami Khoury')
    statements.data[nour['id']] = (*tc61(nour['id']), [])
    client = app.test_client()
    signin(client, 'billing')
    page = client.get(f'/families/{nour["id"]}/statement?language=en')
    assert page.status_code == 200
    text = page.data.decode()
    assert text.count('data-installment=') == 2
    assert 'USD 60.00' in text and 'USD 40.00' in text            # both installments
    assert 'USD 30.00' in text and 'Whish' in text and 'WH-7731' in text   # the payment, allocated
    rows = re.findall(r'<tr data-installment="[^"]+">(.*?)</tr>', text, re.S)
    assert rows[0].rstrip().endswith('USD 30.00</bdi></td>')             # 60 - 30 paid
    assert rows[1].rstrip().endswith('USD 40.00</bdi></td>')      # nothing paid on the second
    usd = re.search(r'<tr data-currency="USD">(.*?)</tr>', text, re.S).group(1)
    assert re.findall(r'USD [\d,.]+', usd) == ['USD 100.00', 'USD 30.00', 'USD 70.00', 'USD 0.00', 'USD 70.00', 'USD 30.00']
    assert 'Overdue' in text


def test_build_statement_matches_tc61():
    installments, allocations = tc61(uuid4())
    result = build_statement(installments, allocations, [])
    assert [line['remaining'] for line in result['lines']] == [Decimal('30.00'), Decimal('40.00')]
    assert result['lines'][0]['payments'][0]['channel'] == 'whish'
    assert result['subtotals'] == [dict(currency='USD', billed=Decimal('100.00'), paid=Decimal('30.00'),
                                        remaining=Decimal('70.00'), earlier=Decimal(0), overdue=Decimal('30.00'),
                                        total_due=Decimal('70.00'))]


def test_allocations_that_do_not_match_the_balance_are_refused():
    installments, allocations = tc61(uuid4())
    allocations[0]['amount'] = Decimal('29.99')
    with pytest.raises(ValueError):
        build_statement(installments, allocations, [])


# ---------- TD-21 AC2: TC-6.3

def test_tc63_separate_subtotals_and_no_converted_total(setup):
    app, families, statements = setup
    family = families.family('Rami Khoury')
    statements.data[family['id']] = (*mixed(family['id']), [])
    client = app.test_client()
    signin(client, 'owner')
    text = client.get(f'/families/{family["id"]}/statement?language=en').data.decode()
    assert subtotal_rows(client.get(f'/families/{family["id"]}/statement?language=en')) == [b'USD', b'LBP']
    usd = re.search(r'<tr data-currency="USD">(.*?)</tr>', text, re.S).group(1)
    lbp = re.search(r'<tr data-currency="LBP">(.*?)</tr>', text, re.S).group(1)
    assert 'USD 20.00' in usd and 'LBP' not in usd
    assert 'LBP 1,000,000' in lbp and 'USD' not in lbp
    # No single total that adds the two currencies, in any form.
    assert 'Grand total' not in text and 'Total (all currencies)' not in text
    assert not re.search(r'1,000,020|1000020|USD 1,000|LBP 20\b', text)
    assert 'never converted' in text


def test_earlier_unpaid_balance_is_carried_per_currency():
    result = build_statement([], [], [dict(currency='LBP', remaining=Decimal('500000'), overdue=Decimal('500000'))])
    assert result['subtotals'] == [dict(currency='LBP', billed=Decimal(0), paid=Decimal(0), remaining=Decimal(0),
                                        earlier=Decimal('500000'), overdue=Decimal('500000'),
                                        total_due=Decimal('500000'))]
    assert not result['nothing_due']


def test_money_keeps_currency_precision():
    assert format_money(Decimal('1234.5'), 'USD') == 'USD 1,234.50'
    assert format_money(Decimal('1000000'), 'LBP') == 'LBP 1,000,000'
    assert format_money(0, 'USD') == 'USD 0.00'


def test_period_parsing_and_default():
    assert default_period(date(2026, 10, 11)) == (date(2026, 9, 1), date(2026, 11, 30))
    assert default_period(date(2026, 12, 2)) == (date(2026, 11, 1), date(2027, 1, 31))
    assert default_period(date(2026, 1, 15)) == (date(2025, 12, 1), date(2026, 2, 28))
    assert parse_period('2026-10-01', '2026-10-31', TODAY) == (date(2026, 10, 1), date(2026, 10, 31), True)
    for bad in (('2026-10-31', '2026-10-01'), ('x', '2026-10-01'), ('2025-01-01', '2026-10-01')):
        assert parse_period(*bad, TODAY) == (date(2026, 9, 1), date(2026, 11, 30), False)


def test_chosen_period_filters_installments_and_bad_dates_say_so(setup):
    app, families, statements = setup
    family = families.family('Rami Khoury')
    statements.data[family['id']] = (*tc61(family['id']), [])
    client = app.test_client()
    signin(client, 'owner')
    page = client.get(f'/families/{family["id"]}/statement?language=en&from=2026-10-01&to=2026-10-15')
    assert page.data.count(b'data-installment=') == 1
    assert statements.calls[-1][2:] == (date(2026, 10, 1), date(2026, 10, 15))
    bad = client.get(f'/families/{family["id"]}/statement?language=en&from=2026-10-15&to=2026-10-01')
    assert bad.status_code == 200 and b'The dates were not valid' in bad.data


# ---------- TD-28 AC1: TN-5, every language

@pytest.mark.parametrize('language', i18n.LANGUAGES)
def test_tn5_complete_text_rtl_and_unchanged_numbers(setup, language):
    app, families, statements = setup
    family = families.family('Rami Khoury')
    installments, _ = mixed(family['id'])
    tc_installments, allocations = tc61(family['id'])
    statements.data[family['id']] = (installments + tc_installments, allocations,
                                     [dict(currency='LBP', remaining=Decimal('250000'), overdue=Decimal('250000'))])
    client = app.test_client()
    signin(client, 'billing')
    page = client.get(f'/families/{family["id"]}/statement?language={language}')
    assert page.status_code == 200
    tag = html_tag(page)
    assert f'lang="{language}"'.encode() in tag
    assert (b'dir="rtl"' if language == 'ar' else b'dir="ltr"') in tag
    text = page.data.decode()
    for key in ('statement.title', 'statement.installments', 'statement.subtotals', 'statement.total_due',
                'statement.payments_heading', 'statement.subtotals_note'):
        assert i18n.catalog(language)[key] in text, key
    # Numbers are identical in every language: Western digits, same separators.
    for number in ('USD 20.00', 'LBP 1,000,000', 'USD 60.00', 'USD 30.00', 'LBP 250,000', 'LBP 1,250,000'):
        assert number in text, number
    assert 'Alexandre-Emmanuel Abi Nader El Khoury Saint-Exupéry' in text      # long names complete
    assert 'groupe du mardi soir' in text and 'اللغة العربية – صف البكالوريا' in text
    assert '10/10/2026' in text and '11/10/2026' in text


def test_statement_uses_the_family_language_by_default(setup):
    app, families, statements = setup
    rami = families.family('Rami Khoury')          # preferred_language = 'ar'
    statements.data[rami['id']] = (*tc61(rami['id']), [])
    client = app.test_client()
    signin(client, 'owner')
    page = client.get(f'/families/{rami["id"]}/statement')
    assert b'lang="ar"' in html_tag(page) and b'dir="rtl"' in html_tag(page)
    assert 'كشف الرسوم'.encode() in page.data
    # Staff toolbar stays in the staff member's interface language.
    assert b'Show statement' in page.data


def test_family_without_language_is_shown_in_interface_language_with_a_note(setup):
    app, families, statements = setup
    maya = families.family('Maya Haddad')          # no preferred language
    client = app.test_client()
    signin(client, 'owner')
    page = client.get(f'/families/{maya["id"]}/statement?lang=fr')
    assert b'lang="fr"' in html_tag(page)
    assert 'Aucune langue préférée'.encode() in page.data


def test_page_is_printable(setup):
    app, families, statements = setup
    family = families.family('Rami Khoury')
    client = app.test_client()
    signin(client, 'owner')
    text = client.get(f'/families/{family["id"]}/statement?language=en').data.decode()
    assert '@media print' in text and '.toolbar' in text and 'data-print' in text
    assert 'td_print.js' in text
    assert client.get('/static/td_print.js').status_code == 200


# ---------- TD-28 AC2: TC-6.4

def test_tc64_unavailable_and_no_stale_statement(setup):
    app, families, statements = setup
    family = families.family('Rami Khoury')
    statements.data[family['id']] = (*tc61(family['id']), [])
    client = app.test_client()
    signin(client, 'owner')
    good = client.get(f'/families/{family["id"]}/statement?language=en')
    assert b'USD 60.00' in good.data
    statements.fail = True
    page = client.get(f'/families/{family["id"]}/statement?language=en')
    assert page.status_code == 503
    assert b'Statement unavailable' in page.data and b'data-statement-unavailable' in page.data
    assert b'USD' not in page.data and b'data-installment' not in page.data
    assert page.headers['Cache-Control'] == 'no-store'
    assert good.headers['Cache-Control'] == 'no-store'      # a browser never re-shows an old statement


# ---------- Access rules (TD-4/TD-5)

def test_attendance_staff_cannot_open_statements(setup):
    app, families, _ = setup
    client = app.test_client()
    signin(client, 'attendance')
    assert client.get(f'/families/{families.family("Rami Khoury")["id"]}/statement').status_code == 403


def test_other_centers_family_is_not_found(setup):
    app, families, statements = setup
    client = app.test_client()
    signin(client, 'owner')
    assert client.get(f'/families/{families.family("B-private Family")["id"]}/statement').status_code == 404


def test_browser_center_claim_is_rejected(setup):
    app, families, _ = setup
    client = app.test_client()
    signin(client, 'owner')
    family = families.family('Rami Khoury')
    assert client.get(f'/families/{family["id"]}/statement?center_id={families.b}').status_code == 400


def test_profile_links_to_statement_and_notices_by_role(setup):
    app, families, _ = setup
    family = families.family('Rami Khoury')
    billing = app.test_client(); signin(billing, 'billing')
    page = billing.get(f'/families/{family["id"]}')
    assert b'/statement' in page.data and b'/notices' in page.data
    attendance = app.test_client(); signin(attendance, 'attendance')
    page = attendance.get(f'/families/{family["id"]}')
    assert b'/statement' not in page.data and b'/notices' in page.data
