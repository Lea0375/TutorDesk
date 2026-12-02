"""TD-6 and TD-7 against real PostgreSQL (migrations 001-007). Runs in CI where DATABASE_URL is set.

TC-2.1  From each of the four Bac tracks, a class with an exam period, schedule and
        capacity 20 keeps those values; with 18 confirmed places availability is 2.
TC-2.2  Capacity 0, -1, 2.5 or a missing schedule: Save rejected, field named, nothing saved.
EX-2.3  A retried Save returns the class already created, with no duplicate.
"""
import os
from datetime import date, timedelta
from uuid import uuid4
import psycopg
import pytest
from werkzeug.security import generate_password_hash
from tutordesk_app import create_app
from tutordesk_app.auth_store import StaffRepository
from tutordesk_app.class_store import ClassFormError, ClassStore
from tutordesk_app.class_templates import EXAM_PERIODS, TRACKS
from test_auth import PASSWORD, csrf, signin

# Always a Monday at least a week ahead: availability only counts students enrolled on or
# before each lesson's date, so fixed calendar dates break once they are in the past.
NEXT_MONDAY = date.today() + timedelta(days=7 + (7 - date.today().weekday()) % 7)

pytestmark = pytest.mark.skipif(not os.getenv('DATABASE_URL'), reason='Requires real PostgreSQL with migrations 001-007.')

FORM = dict(name='Bac class', subject='Biology', level='Grade 12', bac_track='life_sciences',
            exam_period='first_session', max_enrollment='20', weekday='1', start_time='16:00',
            end_time='18:00', start_date=NEXT_MONDAY.isoformat(), end_date='')


@pytest.fixture
def centers():
    url = os.environ['DATABASE_URL']
    repo = StaffRepository(url)
    made = []
    try:
        data = {}
        for tag in ('A', 'B'):
            username = 'class.' + uuid4().hex
            _, center = repo.bootstrap_owner(tag + ' Owner', tag + '@example.test', username,
                                             generate_password_hash(PASSWORD), center_name=tag + ' Center')
            made.append(center)
            data[tag] = dict(center=center, username=username)
        app = create_app({'TESTING': True, 'SECRET_KEY': 'test-cookie-key', 'AUTH_REPOSITORY': repo})
        yield app, url, data
    finally:
        with repo.connect() as conn:
            for center in made:
                for table in ('enrollments', 'students', 'families', 'class_occurrences', 'classes',
                              'staff_sessions', 'staff_credentials', 'staff'):
                    conn.execute(f'DELETE FROM {table} WHERE center_id=%s', (center,))


def count_classes(url, center):
    with psycopg.connect(url) as conn:
        return conn.execute('SELECT count(*) FROM classes WHERE center_id=%s', (center,)).fetchone()[0]


def enroll(url, center, class_id, how_many):
    with psycopg.connect(url) as conn:
        family = conn.execute("INSERT INTO families(center_id,parent_name) VALUES(%s,'Test family') RETURNING id",
                              (center,)).fetchone()[0]
        for n in range(how_many):
            student = conn.execute("INSERT INTO students(center_id,family_id,first_name,last_name) "
                                   "VALUES(%s,%s,%s,'Test') RETURNING id", (center, family, f'S{n}')).fetchone()[0]
            conn.execute("INSERT INTO enrollments(center_id,class_id,student_id,tuition_currency,tuition_amount) "
                         "VALUES(%s,%s,%s,'USD',100)", (center, class_id, student))


def test_td7_template_tracks_match_the_database_enum(centers):
    _, url, _ = centers
    with psycopg.connect(url) as conn:
        enum = tuple(conn.execute('SELECT unnest(enum_range(NULL::bac_track))::text').fetchall())
    assert tuple(row[0] for row in enum) == TRACKS


@pytest.mark.parametrize('track', TRACKS)
def test_tc21_each_track_retains_values_and_shows_2_places_with_18_booked(centers, track):
    _, url, data = centers
    center = data['A']['center']
    row, created = ClassStore(url, center).create_class(uuid4(), dict(FORM, bac_track=track, name='Bac ' + track,
                                                                       exam_period=EXAM_PERIODS[-1]))
    assert created
    assert (row['bac_track'], row['exam_period'], row['max_enrollment'], row['weekday']) == \
           (track, EXAM_PERIODS[-1], 20, 1)
    assert row['start_time'].strftime('%H:%M') == '16:00' and row['end_time'].strftime('%H:%M') == '18:00'
    assert row['sessions'] == 16                       # no end date -> 16 weekly sessions
    enroll(url, center, row['id'], 18)
    with psycopg.connect(url) as conn:
        places = conn.execute('''SELECT a.available_places FROM get_occurrence_availability(%s) a
            JOIN class_occurrences o ON o.id=a.occurrence_id WHERE o.class_id=%s AND o.starts_at>=now() ORDER BY o.starts_at LIMIT 1''',
            (center, row['id'])).fetchone()[0]
    assert places == 2


def test_sessions_fall_on_the_chosen_weekday_in_beirut_time(centers):
    _, url, data = centers
    center = data['A']['center']
    row, _ = ClassStore(url, center).create_class(uuid4(), dict(FORM, weekday='3', start_date=NEXT_MONDAY.isoformat(),
                                                                  end_date=(NEXT_MONDAY + timedelta(days=44)).isoformat()))
    with psycopg.connect(url) as conn:
        starts = conn.execute('''SELECT (starts_at AT TIME ZONE 'Asia/Beirut') FROM class_occurrences
            WHERE class_id=%s ORDER BY starts_at''', (row['id'],)).fetchall()
    assert len(starts) == 7 == row['sessions']        # 7 Wednesdays in the 45 days from a Monday
    assert all(s[0].isoweekday() == 3 and s[0].strftime('%H:%M') == '16:00' for s in starts)


@pytest.mark.parametrize('changes,field,code', [
    (dict(max_enrollment='0'), 'max_enrollment', 'must_be_positive'),
    (dict(max_enrollment='-1'), 'max_enrollment', 'must_be_positive'),
    (dict(max_enrollment='2.5'), 'max_enrollment', 'not_an_integer'),
    (dict(weekday='', start_time='', end_time='', start_date=''), 'start_time', 'required'),
    (dict(end_time='15:00'), 'end_time', 'before_start'),
])
def test_tc22_invalid_values_are_rejected_named_and_nothing_saved(centers, changes, field, code):
    _, url, data = centers
    center = data['A']['center']
    with pytest.raises(ClassFormError) as caught:
        ClassStore(url, center).create_class(uuid4(), dict(FORM, **changes))
    assert caught.value.fields[field] == code
    assert count_classes(url, center) == 0


def test_ex23_retried_save_returns_the_same_class_without_duplicate(centers):
    _, url, data = centers
    center = data['A']['center']
    submission = uuid4()
    first, created = ClassStore(url, center).create_class(submission, FORM)
    again, created_again = ClassStore(url, center).create_class(submission, FORM)
    assert created and not created_again and first['id'] == again['id']
    assert count_classes(url, center) == 1 and again['sessions'] == 16


def test_screen_flow_creates_and_shows_the_class_in_postgres(centers):
    app, url, data = centers
    client = app.test_client()
    signin(client, data['A']['username'])
    page = client.get('/classes/new?template=sociology_economics').data.decode()
    submission = page.split('name="submission_id" value="')[1].split('"')[0]
    response = client.post('/classes/new', data=dict(FORM, bac_track='sociology_economics', name='Bac SE Economics',
                                                     csrf=csrf(client, '/classes/new'), submission_id=submission))
    assert response.status_code == 302
    detail = client.get(response.headers['Location'])
    assert b'Class saved.' in detail.data and b'Sociology and Economics' in detail.data
    assert b'16 weekly sessions' in detail.data
    assert b'Bac SE Economics' in client.get('/classes/manage').data
    assert b'Bac SE Economics' in client.get('/classes').data          # sessions appear on TD-8's page


def test_screen_rejects_bad_capacity_on_real_postgres(centers):
    app, url, data = centers
    client = app.test_client()
    signin(client, data['A']['username'])
    page = client.get('/classes/new').data.decode()
    submission = page.split('name="submission_id" value="')[1].split('"')[0]
    response = client.post('/classes/new', data=dict(FORM, max_enrollment='2.5', csrf=csrf(client, '/classes/new'),
                                                     submission_id=submission))
    assert response.status_code == 422 and b'Enter a whole number, for example 20.' in response.data
    assert count_classes(url, data['A']['center']) == 0


def test_other_center_cannot_see_the_class(centers):
    app, url, data = centers
    row, _ = ClassStore(url, data['A']['center']).create_class(uuid4(), dict(FORM, name='A-only class'))
    client = app.test_client()
    signin(client, data['B']['username'])
    assert client.get(f'/classes/{row["id"]}/details').status_code == 404
    assert b'A-only class' not in client.get('/classes/manage').data
    assert ClassStore(url, data['B']['center']).get_class(row['id']) is None
