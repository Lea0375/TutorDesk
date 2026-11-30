"""TD-29 against real PostgreSQL (migrations 001+ including 029). Runs in CI where DATABASE_URL is set."""
import os
from uuid import uuid4
import psycopg
import pytest
from tutordesk_app import create_app
from tutordesk_app.notice_store import NoticeStore
from billing_fixtures import cleanup, make_center, staff_repo
from test_auth import csrf, signin

pytestmark = pytest.mark.skipif(not os.getenv('DATABASE_URL'), reason='Requires real PostgreSQL with the team migrations.')


@pytest.fixture
def centers():
    url = os.environ['DATABASE_URL']
    repo = staff_repo(url)
    made = []
    try:
        a = make_center(repo, 'A', language='fr'); made.append(a['center'])
        b = make_center(repo, 'B', language='en'); made.append(b['center'])
        app = create_app({'TESTING': True, 'SECRET_KEY': 'test-cookie-key', 'AUTH_REPOSITORY': repo})
        yield app, repo, url, a, b
    finally:
        cleanup(repo, made)


def stored(url, family_id):
    with psycopg.connect(url) as conn:
        return conn.execute('''SELECT kind::text,language::text,status::text,recipient_phone,body,sent_at IS NOT NULL,sent_by
            FROM parent_notices WHERE family_id=%s ORDER BY created_at''', (family_id,)).fetchall()


def test_ac1_french_fee_notice_from_real_balances_then_sent(centers):
    app, _, url, a, _ = centers
    client = app.test_client()
    signin(client, a['username'])
    page_url = f'/families/{a["family"]}/notices/new/fee'
    page = client.get(page_url)
    assert page.status_code == 200
    text = page.data.decode()
    assert 'data-language="fr"' in text and 'Bonjour Nour A' in text
    assert 'USD 70.00 restant dû, dont USD 30.00 en retard' in text      # TC-6.1 balances
    assert '+96170000000' in text
    body = text.split('name="body"', 1)[1].split('>', 1)[1].split('</textarea>', 1)[0]
    response = client.post(page_url, data={'csrf': csrf(client, page_url), 'body': body.replace('&#39;', "'")})
    assert response.status_code == 302
    rows = stored(url, a['family'])
    assert [(r[0], r[1], r[2], r[3], r[5]) for r in rows] == [('fee', 'fr', 'draft', '+96170000000', False)]
    notice_id = response.headers['Location'].split('/notices/')[1].split('?')[0]
    sent = client.post(f'/families/{a["family"]}/notices/{notice_id}/sent', data={'csrf': csrf(client, response.headers['Location'])})
    assert sent.status_code == 302
    rows = stored(url, a['family'])
    assert rows[0][2] == 'sent' and rows[0][5] is True and rows[0][6] is not None


def test_ac2_missing_language_blocks_against_postgres(centers):
    app, repo, url, a, _ = centers
    with repo.connect() as conn:
        conn.execute('UPDATE families SET preferred_language=NULL WHERE id=%s', (a['family'],))
    client = app.test_client()
    signin(client, a['username'])
    page = client.get(f'/families/{a["family"]}/notices/new/fee')
    assert page.status_code == 409 and b'Choose a preferred language' in page.data
    assert stored(url, a['family']) == []


def test_database_allows_only_draft_or_sent(centers):
    _, repo, url, a, _ = centers
    store = NoticeStore(url, a['center'])
    family = store.family(a['family'])
    with repo.connect() as conn:
        staff_id = conn.execute('SELECT id FROM staff WHERE center_id=%s', (a['center'],)).fetchone()['id']
    notice_id = store.create_draft(family, 'fee', 'fr', 'Bonjour', staff_id)
    with psycopg.connect(url) as conn:
        with pytest.raises(psycopg.errors.InvalidTextRepresentation):
            conn.execute("UPDATE parent_notices SET status='delivered' WHERE id=%s", (notice_id,))
    with psycopg.connect(url) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):          # Sent needs who and when
            conn.execute("UPDATE parent_notices SET status='sent' WHERE id=%s", (notice_id,))
    with psycopg.connect(url) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):          # never without a contact
            conn.execute('UPDATE parent_notices SET recipient_phone=NULL,recipient_email=NULL WHERE id=%s', (notice_id,))
    assert store.mark_sent(a['family'], notice_id, staff_id) == 'sent'
    assert store.mark_sent(a['family'], notice_id, staff_id) == 'already_sent'


def test_other_center_cannot_read_or_send_notices(centers):
    app, repo, url, a, b = centers
    store_b = NoticeStore(url, b['center'])
    with repo.connect() as conn:
        staff_b = conn.execute('SELECT id FROM staff WHERE center_id=%s', (b['center'],)).fetchone()['id']
    notice_id = store_b.create_draft(store_b.family(b['family']), 'fee', 'en', 'Hello', staff_b)
    client = app.test_client()
    signin(client, a['username'])
    assert client.get(f'/families/{b["family"]}/notices/{notice_id}').status_code == 404
    response = client.post(f'/families/{b["family"]}/notices/{notice_id}/sent', data={'csrf': csrf(client, '/workspace')})
    assert response.status_code == 404
    store_a = NoticeStore(url, a['center'])
    assert store_a.notice(b['family'], notice_id) is None
    assert store_a.mark_sent(b['family'], notice_id, staff_b) is None
    assert stored(url, b['family'])[0][2] == 'draft'


def test_notice_cannot_point_at_another_centers_family(centers):
    _, repo, url, a, b = centers
    with repo.connect() as conn:
        staff_a = conn.execute('SELECT id FROM staff WHERE center_id=%s', (a['center'],)).fetchone()['id']
    with psycopg.connect(url) as conn:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute('''INSERT INTO parent_notices(center_id,family_id,kind,language,recipient_name,recipient_phone,body,created_by)
                VALUES(%s,%s,'fee','en','X','71',%s,%s)''', (a['center'], b['family'], 'Hi', staff_a))


def test_lesson_reminder_lists_upcoming_occurrences(centers):
    app, repo, url, a, _ = centers
    with repo.connect() as conn:
        conn.execute('''INSERT INTO class_occurrences(center_id,class_id,starts_at,ends_at)
            VALUES(%s,%s,now()+interval '2 days',now()+interval '2 days 90 minutes')''', (a['center'], a['cls']))
    lessons = NoticeStore(url, a['center']).upcoming_lessons(a['family'])
    assert [(row['student'], row['class_name']) for row in lessons] == [('Sara', 'Math GS')]
    assert NoticeStore(url, uuid4()).upcoming_lessons(a['family']) == []
