"""TD-29 parent notice: generate, review, copy or share, mark Sent.

AC1  French family with contact -> fee notice in French, correct amount, recipient shown for review.
AC2  No contact or no language -> blocked, missing field named (TC-7.2).
AC3  Arabic template missing -> blocked, no other language substituted (TC-7.3).
AC4  Status shows only Draft or Sent (manual); Delivered never appears.
"""
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from uuid import uuid4
import pytest
from tutordesk_app import create_app, i18n, notice_templates
from tutordesk_app.notices import NoticeBlocked, blocking_reasons, compose, template_for
from test_auth import MemoryStaff, csrf, signin
from test_family_profile import FakeFamilies

DELIVERED_WORDS = ('Delivered', 'delivered', 'Livré', 'livré', 'تم التسليم', 'تم الاستلام', 'وصل')


class FakeNotices:
    def __init__(self, families):
        self.families = families
        self.balances = {}            # family_id -> rows
        self.lessons = {}             # family_id -> rows
        self.notices = []
        self.writes = []

    def factory(self, url, center):
        state = self

        def fam(family_id):
            return next((f for f in state.families.families if f['id'] == family_id and f['center_id'] == center), None)

        class Bound:
            def family(self, family_id):
                f = fam(family_id)
                if f is None:
                    return None
                return dict({k: f[k] for k in ('id', 'parent_name', 'phone', 'email', 'preferred_language')},
                            center_name='Center A', timezone='Asia/Beirut')

            def fee_balances(self, family_id):
                return deepcopy(state.balances.get(family_id, []))

            def upcoming_lessons(self, family_id, days=14):
                return deepcopy(state.lessons.get(family_id, []))

            def notices(self, family_id):
                return [deepcopy(n) for n in state.notices if n['center_id'] == center and n['family_id'] == family_id]

            def notice(self, family_id, notice_id):
                return next((deepcopy(n) for n in state.notices if n['center_id'] == center
                             and n['family_id'] == family_id and n['id'] == notice_id), None)

            def create_draft(self, family, kind, language, body, staff_id):
                row = dict(id=uuid4(), center_id=center, family_id=family['id'], kind=kind, language=language,
                           recipient_name=family['parent_name'], recipient_phone=family['phone'],
                           recipient_email=family['email'], body=body, status='draft', created_by=staff_id,
                           created_at=datetime(2026, 11, 29, 10), sent_at=None)
                state.notices.append(row)
                state.writes.append(('create', row['id']))
                return row['id']

            def mark_sent(self, family_id, notice_id, staff_id):
                for n in state.notices:
                    if n['center_id'] == center and n['family_id'] == family_id and n['id'] == notice_id:
                        if n['status'] == 'sent':
                            return 'already_sent'
                        n.update(status='sent', sent_at=datetime(2026, 11, 29, 11), sent_by=staff_id)
                        state.writes.append(('sent', notice_id))
                        return 'sent'
                return None
        return Bound()


@pytest.fixture
def setup():
    auth = MemoryStaff()
    families = FakeFamilies(auth.center, uuid4())
    nadine = families.add_family(auth.center, 'Nadine Saliba', phone='03 555 777', email='nadine@example.test',
                                 language='fr', children=('Joe',))
    notices = FakeNotices(families)
    notices.balances[nadine['id']] = [dict(currency='USD', remaining=Decimal('70.00'), overdue=Decimal('30.00')),
                                      dict(currency='LBP', remaining=Decimal('1000000'), overdue=Decimal('0'))]
    app = create_app({'TESTING': True, 'AUTH_REPOSITORY': auth, 'FAMILY_STORE_FACTORY': families.factory,
                      'NOTICE_STORE_FACTORY': notices.factory})
    return app, families, notices, nadine


def prepare(client, family_id, kind='fee'):
    return client.get(f'/families/{family_id}/notices/new/{kind}')


def save(client, family_id, body, kind='fee'):
    page = f'/families/{family_id}/notices/new/{kind}'
    return client.post(page, data={'csrf': csrf(client, page), 'body': body})


# ---------- AC1

def test_ac1_fee_notice_in_french_with_amount_and_recipient(setup):
    app, _, notices, nadine = setup
    client = app.test_client()
    signin(client, 'billing')
    page = prepare(client, nadine['id'])
    assert page.status_code == 200
    text = page.data.decode()
    assert 'data-language="fr"' in text
    assert 'Bonjour Nadine Saliba' in text
    assert 'USD 70.00 restant dû, dont USD 30.00 en retard' in text
    assert 'LBP 1,000,000 restant dû' in text
    assert 'Nadine Saliba' in text and '03 555 777' in text and 'nadine@example.test' in text   # recipient shown
    assert 'Draft' in text and not notices.writes          # reviewed before anything is saved


def test_saving_creates_a_draft_and_recipient_comes_from_the_profile(setup):
    app, _, notices, nadine = setup
    client = app.test_client()
    signin(client, 'billing')
    response = save(client, nadine['id'], 'Bonjour Nadine,\nMerci.')
    assert response.status_code == 302 and 'done=saved' in response.headers['Location']
    notice = notices.notices[0]
    assert notice['status'] == 'draft' and notice['language'] == 'fr' and notice['body'] == 'Bonjour Nadine,\nMerci.'
    assert notice['recipient_phone'] == '03 555 777' and notice['recipient_email'] == 'nadine@example.test'
    detail = client.get(response.headers['Location'])
    assert b'Draft saved.' in detail.data and b'data-status="draft"' in detail.data
    assert b'data-copy-target="notice-text"' in detail.data and b'mailto:nadine@example.test' in detail.data


def test_empty_text_is_rejected(setup):
    app, _, notices, nadine = setup
    client = app.test_client()
    signin(client, 'billing')
    response = save(client, nadine['id'], '   ')
    assert response.status_code == 422 and b'cannot be empty' in response.data and not notices.writes


def test_compose_lesson_reminder_in_family_language():
    family = dict(parent_name='Rami', phone='71', email=None, preferred_language='ar')
    lessons = [dict(student='Karim', class_name='Math GS', local_start=datetime(2026, 12, 1, 16, 0))]
    language, body = compose('lesson', family, 'Center A', lessons)
    assert language == 'ar' and 'Karim: Math GS بتاريخ 01/12/2026 الساعة 16:00' in body


# ---------- AC2: TC-7.2

@pytest.mark.parametrize('name,missing', [('Maya Haddad', 'Choose a preferred language'),
                                          ('No Contact Family', 'Add a phone number or an email')])
def test_ac2_missing_language_or_contact_blocks_and_names_the_field(setup, name, missing):
    app, families, notices, _ = setup
    if name == 'No Contact Family':
        families.add_family(families.a, name, phone=None, email=None, language='en')
    family = families.family(name)
    notices.balances[family['id']] = [dict(currency='USD', remaining=Decimal('20.00'), overdue=Decimal('0'))]
    client = app.test_client()
    signin(client, 'owner')
    page = prepare(client, family['id'])
    assert page.status_code == 409 and b'data-blocked' in page.data
    assert missing.encode() in page.data
    assert save(client, family['id'], 'Hello').status_code == 409 and not notices.writes


def test_ac2_mark_sent_rechecks_the_profile_now(setup):
    app, families, notices, nadine = setup
    client = app.test_client()
    signin(client, 'billing')
    location = save(client, nadine['id'], 'Bonjour').headers['Location']
    notice_id = notices.notices[0]['id']
    families.family('Nadine Saliba').update(phone=None, email=None)      # contact removed after drafting
    url = f'/families/{nadine["id"]}/notices/{notice_id}/sent'
    response = client.post(url, data={'csrf': csrf(client, location)})
    assert response.status_code == 409 and b'Add a phone number or an email' in response.data
    assert notices.notices[0]['status'] == 'draft'


# ---------- AC3: TC-7.3

def test_ac3_missing_arabic_template_blocks_without_substitution(setup, monkeypatch):
    app, families, notices, _ = setup
    rami = families.family('Rami Khoury')                                 # Arabic preference
    notices.balances[rami['id']] = [dict(currency='USD', remaining=Decimal('20.00'), overdue=Decimal('0'))]
    monkeypatch.delitem(notice_templates.TEMPLATES['fee'], 'ar')
    client = app.test_client()
    signin(client, 'owner')
    page = prepare(client, rami['id'])
    assert page.status_code == 409
    assert b'The Arabic template for this notice is missing. Nothing was written in another language.' in page.data
    for other in (b'Dear ', b'Bonjour', b'outstanding'):
        assert other not in page.data
    assert save(client, rami['id'], 'Dear Rami').status_code == 409 and not notices.writes


def test_ac3_template_removed_after_draft_blocks_mark_sent(setup, monkeypatch):
    app, families, notices, _ = setup
    rami = families.family('Rami Khoury')
    notices.balances[rami['id']] = [dict(currency='USD', remaining=Decimal('20.00'), overdue=Decimal('0'))]
    client = app.test_client()
    signin(client, 'owner')
    location = save(client, rami['id'], 'حضرة رامي').headers['Location']
    monkeypatch.delitem(notice_templates.TEMPLATES['fee'], 'ar')
    response = client.post(f'/families/{rami["id"]}/notices/{notices.notices[0]["id"]}/sent',
                           data={'csrf': csrf(client, location)})
    assert response.status_code == 409 and b'Arabic template' in response.data
    assert notices.notices[0]['status'] == 'draft'


def test_compose_never_falls_back(monkeypatch):
    monkeypatch.delitem(notice_templates.TEMPLATES['lesson'], 'fr')
    family = dict(parent_name='N', phone='71', email=None, preferred_language='fr')
    assert template_for('lesson', 'fr') is None
    with pytest.raises(NoticeBlocked) as blocked:
        compose('lesson', family, 'C', [dict(student='J', class_name='M', local_start=datetime(2026, 12, 1, 16))])
    assert blocked.value.reasons == [('notice.missing_template', {'language_code': 'fr'})]
    assert blocking_reasons(family, 'fee') == []


# ---------- AC4: Draft or Sent only

def test_ac4_mark_sent_once_and_never_delivered(setup):
    app, _, notices, nadine = setup
    client = app.test_client()
    signin(client, 'billing')
    location = save(client, nadine['id'], 'Bonjour').headers['Location']
    notice_id = notices.notices[0]['id']
    url = f'/families/{nadine["id"]}/notices/{notice_id}/sent'
    first = client.post(url, data={'csrf': csrf(client, location)})
    assert first.status_code == 302 and 'done=sent' in first.headers['Location']
    detail = client.get(first.headers['Location'])
    assert b'data-status="sent"' in detail.data and b'Notice marked Sent.' in detail.data
    assert b'Mark as Sent' not in detail.data
    again = client.post(url, data={'csrf': csrf(client, first.headers['Location'])})
    assert 'done=already' in again.headers['Location'] and notices.writes.count(('sent', notice_id)) == 1
    for language in i18n.LANGUAGES:
        for path in (f'/families/{nadine["id"]}/notices', first.headers['Location']):
            text = client.get(path + ('&' if '?' in path else '?') + f'lang={language}').data.decode()
            assert not any(word in text for word in DELIVERED_WORDS), (language, path)


def test_ac4_no_delivered_status_anywhere_in_text():
    for code in i18n.LANGUAGES:
        statuses = {k: v for k, v in i18n.catalog(code).items() if k.startswith('notice.status.')}
        assert set(statuses) == {'notice.status.draft', 'notice.status.sent'}
        assert not any(word in ' '.join(i18n.catalog(code).values()) for word in DELIVERED_WORDS)


def test_mark_sent_requires_csrf(setup):
    app, _, notices, nadine = setup
    client = app.test_client()
    signin(client, 'billing')
    save(client, nadine['id'], 'Bonjour')
    response = client.post(f'/families/{nadine["id"]}/notices/{notices.notices[0]["id"]}/sent', data={})
    assert response.status_code == 403 and notices.notices[0]['status'] == 'draft'


# ---------- Roles and center isolation

def test_roles_per_notice_type(setup):
    app, _, notices, nadine = setup
    attendance = app.test_client(); signin(attendance, 'attendance')
    assert prepare(attendance, nadine['id'], 'fee').status_code == 403
    listing = attendance.get(f'/families/{nadine["id"]}/notices')
    assert b'Prepare lesson reminder' in listing.data and b'Prepare fee notice' not in listing.data
    billing = app.test_client(); signin(billing, 'billing')
    assert prepare(billing, nadine['id'], 'lesson').status_code == 403
    assert billing.get(f'/families/{nadine["id"]}/notices/new/other').status_code == 404


def test_lesson_reminder_needs_upcoming_lessons(setup):
    app, _, notices, nadine = setup
    client = app.test_client(); signin(client, 'attendance')
    assert b'No upcoming lessons' in prepare(client, nadine['id'], 'lesson').data
    notices.lessons[nadine['id']] = [dict(student='Joe', class_name='Physique', local_start=datetime(2026, 12, 2, 17, 30))]
    page = prepare(client, nadine['id'], 'lesson')
    assert page.status_code == 200 and 'Joe : Physique le 02/12/2026 à 17:30'.encode() in page.data


def test_no_balance_means_no_fee_notice(setup):
    app, families, notices, _ = setup
    rami = families.family('Rami Khoury')
    client = app.test_client(); signin(client, 'billing')
    page = prepare(client, rami['id'])
    assert page.status_code == 409 and b'no outstanding balance' in page.data


def test_other_centers_family_and_notices_are_not_found(setup):
    app, families, notices, _ = setup
    foreign = families.family('B-private Family')
    client = app.test_client(); signin(client, 'owner')
    assert client.get(f'/families/{foreign["id"]}/notices').status_code == 404
    assert prepare(client, foreign['id']).status_code == 404
    assert client.get(f'/families/{foreign["id"]}/notices/{uuid4()}').status_code == 404
    response = client.post(f'/families/{foreign["id"]}/notices/{uuid4()}/sent', data={'csrf': csrf(client, '/workspace')})
    assert response.status_code == 404 and not notices.writes


def test_templates_exist_for_every_kind_and_language():
    for kind in ('fee', 'lesson'):
        for language in i18n.LANGUAGES:
            assert template_for(kind, language) is not None, (kind, language)
