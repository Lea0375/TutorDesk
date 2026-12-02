"""Demo features: live available places (FR-3, NF-7) and the last-seat race message (FR-4, TC-1.3).

The race itself is enforced by TD-10's database lock; these tests check what staff SEE.
"""
import os
import threading
from datetime import date, timedelta
from uuid import uuid4
import psycopg
import pytest
from werkzeug.security import generate_password_hash
from tutordesk_app import create_app
from tutordesk_app.auth_store import StaffRepository
from tutordesk_app.class_store import ClassStore
from test_auth import PASSWORD, MemoryStaff, csrf, signin
from test_center_scope import FakeCenters

FULL = b'This class is full. Another enrollment took the last place.'


# ---------- without a database

@pytest.fixture
def fake():
    auth = MemoryStaff()
    data = FakeCenters(auth.center, uuid4())
    app = create_app({'TESTING': True, 'AUTH_REPOSITORY': auth, 'CENTER_REPOSITORY_FACTORY': data.factory})
    return app, auth, data


def test_live_places_returns_only_this_centers_counts(fake):
    app, auth, data = fake
    client = app.test_client()
    signin(client, 'attendance')
    body = client.get('/classes/live-places').get_json()
    mine = {str(s['occurrence_id']) for s in data.sessions if s['center_id'] == auth.center}
    assert {s['occurrence_id'] for s in body['sessions']} == mine
    assert all(set(s) == {'occurrence_id', 'status', 'available_places'} for s in body['sessions'])


def test_live_places_needs_sign_in(fake):
    app, _, _ = fake
    response = app.test_client().get('/classes/live-places')
    assert response.status_code == 302 and '/login' in response.headers['Location']


def test_classes_page_has_the_live_updater(fake):
    app, _, _ = fake
    client = app.test_client()
    signin(client, 'owner')
    page = client.get('/classes').data
    assert b'data-occurrence=' in page and b'/classes/live-places' in page and b'setInterval(refresh, 3000)' in page


# ---------- real PostgreSQL

needs_db = pytest.mark.skipif(not os.getenv('DATABASE_URL'), reason='Requires real PostgreSQL with migrations 001-007.')


@pytest.fixture
def center():
    url = os.environ['DATABASE_URL']
    repo = StaffRepository(url)
    username = 'live.' + uuid4().hex
    _, center_id = repo.bootstrap_owner('Live Owner', 'live@example.test', username,
                                        generate_password_hash(PASSWORD), center_name='Live Center')
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-cookie-key', 'AUTH_REPOSITORY': repo})
    row, _ = ClassStore(url, center_id).create_class(uuid4(), dict(
        name='Last seat class', max_enrollment='1', weekday='1', start_time='16:00', end_time='18:00',
        start_date=(date.today() + timedelta(days=14)).isoformat(),
        end_date=(date.today() + timedelta(days=42)).isoformat()))
    with psycopg.connect(url) as conn:
        occurrence = conn.execute('SELECT id FROM class_occurrences WHERE class_id=%s ORDER BY starts_at LIMIT 1',
                                  (row['id'],)).fetchone()[0]
    try:
        yield app, url, username, occurrence
    finally:
        with repo.connect() as conn:
            for table in ('enrollments', 'students', 'families', 'class_occurrences', 'classes',
                          'staff_sessions', 'staff_credentials', 'staff'):
                conn.execute(f'DELETE FROM {table} WHERE center_id=%s', (center_id,))


def enrollment(client, occurrence, name):
    return dict(csrf=csrf(client, '/enrollment'), first_name=name, last_name='Test', parent_name='Parent ' + name,
                phone='71000000', email='', occurrence_id=str(occurrence), tuition_amount='100',
                currency='USD', language='en')


def places(client, occurrence):
    sessions = client.get('/classes/live-places').get_json()['sessions']
    return next(s['available_places'] for s in sessions if s['occurrence_id'] == str(occurrence))


@needs_db
def test_enrolling_on_one_device_lowers_places_seen_on_another(center):
    app, _, username, occurrence = center
    laptop, phone = app.test_client(), app.test_client()
    signin(laptop, username)
    signin(phone, username)
    assert places(laptop, occurrence) == 1
    assert phone.post('/enrollment', data=enrollment(phone, occurrence, 'Rami')).status_code == 302
    assert places(laptop, occurrence) == 0        # the laptop's next 3-second poll shows Full


@needs_db
def test_second_enrollment_in_a_full_class_says_full(center):
    app, _, username, occurrence = center
    client = app.test_client()
    signin(client, username)
    assert client.post('/enrollment', data=enrollment(client, occurrence, 'Rami')).status_code == 302
    second = client.post('/enrollment', data=enrollment(client, occurrence, 'Lara'))
    assert second.status_code == 422 and FULL in second.data


@needs_db
def test_two_phones_press_confirm_together_only_one_wins(center):
    """TC-1.3 as performed in the demo: both requests are sent at the same moment."""
    app, url, username, occurrence = center
    phones = [app.test_client(), app.test_client()]
    forms = []
    for n, phone in enumerate(phones):
        signin(phone, username)
        forms.append(enrollment(phone, occurrence, f'Student{n}'))
    start = threading.Barrier(2)
    results = [None, None]

    def press(n):
        start.wait()
        results[n] = phones[n].post('/enrollment', data=forms[n])

    threads = [threading.Thread(target=press, args=(n,)) for n in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    codes = sorted(r.status_code for r in results)
    assert codes == [302, 422]
    loser = next(r for r in results if r.status_code == 422)
    assert FULL in loser.data
    with psycopg.connect(url) as conn:
        booked = conn.execute('''SELECT count(*) FROM enrollments e JOIN class_occurrences o ON o.class_id=e.class_id
            WHERE o.id=%s AND e.status='confirmed' ''', (occurrence,)).fetchone()[0]
    assert booked == 1
