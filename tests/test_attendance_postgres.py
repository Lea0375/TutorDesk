"""TD-14 lesson roster and TD-15 attendance history against real PostgreSQL (Michael).

TC-3.1  20-student roster: 19 Present + 1 Absent saved, one makeup booked for the absence,
        then attendance and the linked makeup appear in the student history.
TC-3.2  One student left Unmarked: stays Unmarked and the roster is labeled incomplete.
Also: Unmarked is never inferred as Absent (EX-3.1), an absence linked to a makeup stays
Absent (TD-3 foreign key), roles (UC-3 precondition), center isolation (NF-1).
"""
import os
from datetime import date, timedelta
from uuid import uuid4
import psycopg
import pytest
from werkzeug.security import generate_password_hash
from tutordesk_app import create_app
from tutordesk_app.attendance_store import AttendanceStore, RosterError
from tutordesk_app.auth_store import StaffRepository
from tutordesk_app.class_store import ClassStore
from test_auth import PASSWORD, csrf, signin

pytestmark = pytest.mark.skipif(not os.getenv('DATABASE_URL'), reason='Requires real PostgreSQL with all migrations.')

NEXT_MONDAY = date.today() + timedelta(days=7 + (7 - date.today().weekday()) % 7)
BIO = dict(subject='Biology', level='Grade 12', bac_track='life_sciences', exam_period='first_session',
           max_enrollment='20', start_time='16:00', end_time='18:00', start_date=NEXT_MONDAY.isoformat(), end_date='')


def add_staff(url, center, username, role):
    with psycopg.connect(url) as conn:
        staff = conn.execute("INSERT INTO staff(center_id,full_name,email,role,access_role) "
                             "VALUES(%s,%s,%s,'staff',%s) RETURNING id",
                             (center, username.title(), username + '@example.test', role)).fetchone()[0]
        conn.execute('INSERT INTO staff_credentials(center_id,staff_id,login_name,password_hash) VALUES(%s,%s,%s,%s)',
                     (center, staff, username, generate_password_hash(PASSWORD)))
    return staff


def first_lesson(url, class_id):
    with psycopg.connect(url) as conn:
        return conn.execute('SELECT id FROM class_occurrences WHERE class_id=%s ORDER BY starts_at LIMIT 1',
                            (class_id,)).fetchone()[0]


@pytest.fixture
def center():
    url = os.environ['DATABASE_URL']
    repo = StaffRepository(url)
    tag = uuid4().hex[:10]
    made = []
    try:
        owner_name = 'att.' + tag
        owner, center_id = repo.bootstrap_owner('Att Owner', owner_name + '@example.test', owner_name,
                                                generate_password_hash(PASSWORD), center_name='Attendance Center')
        made.append(center_id)
        karim = 'karim.' + tag
        nadine = 'nadine.' + tag
        add_staff(url, center_id, karim, 'attendance_staff')
        add_staff(url, center_id, nadine, 'billing_staff')
        classes = ClassStore(url, center_id)
        tue, _ = classes.create_class(uuid4(), dict(BIO, name='Bio Tuesday', weekday='2'))
        thu, _ = classes.create_class(uuid4(), dict(BIO, name='Bio Thursday', weekday='4'))
        with psycopg.connect(url) as conn:
            family = conn.execute("INSERT INTO families(center_id,parent_name,phone) VALUES(%s,'Nour Khoury','71123456') "
                                  "RETURNING id", (center_id,)).fetchone()[0]
            students = []
            for n in range(20):
                sid = conn.execute("INSERT INTO students(center_id,family_id,first_name,last_name) VALUES(%s,%s,%s,%s) "
                                   "RETURNING id", (center_id, family, f'S{n:02d}', 'Khoury')).fetchone()[0]
                conn.execute("INSERT INTO enrollments(center_id,class_id,student_id,tuition_currency,tuition_amount) "
                             "VALUES(%s,%s,%s,'USD',100)", (center_id, tue['id'], sid))
                students.append(sid)
        other_owner = 'other.' + tag
        _, other_center = repo.bootstrap_owner('Other Owner', other_owner + '@example.test', other_owner,
                                               generate_password_hash(PASSWORD), center_name='Other Center')
        made.append(other_center)
        app = create_app({'TESTING': True, 'SECRET_KEY': 'test-cookie-key', 'AUTH_REPOSITORY': repo})
        yield dict(app=app, url=url, center=center_id, owner=owner, owner_name=owner_name, karim=karim, nadine=nadine,
                   other=other_owner, tue=tue, thu=thu, students=students,
                   lesson=first_lesson(url, tue['id']), thu_lesson=first_lesson(url, thu['id']))
    finally:
        with repo.connect() as conn:
            for c in made:
                for table in ('makeups', 'attendance', 'enrollments', 'students', 'families', 'class_occurrences',
                              'classes', 'staff_sessions', 'staff_credentials', 'staff'):
                    conn.execute(f'DELETE FROM {table} WHERE center_id=%s', (c,))


def statuses(url, lesson):
    with psycopg.connect(url) as conn:
        return dict(conn.execute('SELECT student_id, status::text FROM attendance WHERE occurrence_id=%s',
                                 (lesson,)).fetchall())


def roster_form(client, lesson, marks):
    data = {'csrf': csrf(client, f'/attendance/{lesson}')}
    data.update({f'status_{sid}': status for sid, status in marks.items()})
    return data


def test_roster_lists_every_enrolled_student_as_unmarked_first(center):
    client = center['app'].test_client()
    signin(client, center['karim'])
    page = client.get(f"/attendance/{center['lesson']}")
    assert page.status_code == 200
    html = page.data.decode()
    assert html.count('value="unmarked" checked') == 20                      # UC-3 step 1
    assert '20 unmarked' in html and 'Mark everyone present' in html


def test_tc31_19_present_1_absent_makeup_booked_and_in_history(center):
    url, lesson = center['url'], center['lesson']
    client = center['app'].test_client()
    signin(client, center['karim'])
    absent = center['students'][7]
    marks = {sid: 'present' for sid in center['students']}
    marks[absent] = 'absent'
    saved = client.post(f'/attendance/{lesson}', data=roster_form(client, lesson, marks))
    assert saved.status_code == 302
    page = client.get(saved.headers['Location']).data.decode()
    assert 'Attendance saved.' in page and '19 present' in page and '1 absent' in page
    stored = statuses(url, lesson)
    assert len(stored) == 20 and sum(v == 'present' for v in stored.values()) == 19 and stored[absent] == 'absent'
    # The absence is now on Christy's makeup list and the roster links to it.
    assert 'S07 Khoury' in client.get('/makeups').data.decode()
    with psycopg.connect(url) as conn:
        absence = conn.execute('SELECT id FROM attendance WHERE occurrence_id=%s AND student_id=%s',
                               (lesson, absent)).fetchone()[0]
        conn.execute('SELECT * FROM td16_book_makeup(%s,%s,%s)', (center['center'], absence, center['thu_lesson']))
    assert f'/makeups/absence/{absence}' in client.get(f'/attendance/{lesson}').data.decode()
    history = client.get(f'/students/{absent}/attendance').data.decode()          # TD-15, FR-7
    assert 'Absent' in history and 'Makeup booked' in history and 'Bio Thursday' in history
    # The student also appears on the makeup lesson's roster, marked as a makeup guest.
    guest = client.get(f"/attendance/{center['thu_lesson']}").data.decode()
    assert 'S07 Khoury' in guest and '>Makeup</span>' in guest


def test_tc32_one_unmarked_stays_unmarked_and_roster_is_incomplete(center):
    url, lesson = center['url'], center['lesson']
    client = center['app'].test_client()
    signin(client, center['karim'])
    left = center['students'][3]
    marks = {sid: 'present' for sid in center['students']}
    marks[left] = 'unmarked'
    saved = client.post(f'/attendance/{lesson}', data=roster_form(client, lesson, marks))
    page = client.get(saved.headers['Location']).data.decode()
    assert 'Roster incomplete.' in page and '1 still Unmarked' in page
    assert statuses(url, lesson)[left] == 'unmarked'
    assert 'S03 Khoury' not in client.get('/makeups').data.decode()            # never inferred Absent


def test_students_left_out_of_the_form_are_not_marked_absent(center):
    url, lesson = center['url'], center['lesson']
    store = AttendanceStore(url, center['center'])
    store.save(lesson, {center['students'][0]: 'present'}, center['owner'])
    stored = statuses(url, lesson)
    assert stored == {center['students'][0]: 'present'}                        # nobody else touched


def test_saving_twice_changes_nothing_the_second_time(center):
    url, lesson = center['url'], center['lesson']
    store = AttendanceStore(url, center['center'])
    marks = {sid: 'present' for sid in center['students']}
    store.save(lesson, marks, center['owner'])
    first = statuses(url, lesson)
    store.save(lesson, marks, center['owner'])
    assert statuses(url, lesson) == first and len(first) == 20


def test_absence_with_a_makeup_stays_absent(center):
    url, lesson = center['url'], center['lesson']
    store = AttendanceStore(url, center['center'])
    sid = center['students'][5]
    store.save(lesson, {sid: 'absent'}, center['owner'])
    with psycopg.connect(url) as conn:
        absence = conn.execute('SELECT id FROM attendance WHERE occurrence_id=%s AND student_id=%s', (lesson, sid)).fetchone()[0]
        conn.execute('SELECT * FROM td16_book_makeup(%s,%s,%s)', (center['center'], absence, center['thu_lesson']))
    counts = store.save(lesson, {sid: 'present'}, center['owner'])
    assert statuses(url, lesson)[sid] == 'absent' and counts['locked_kept'] == 1
    page = center['app'].test_client()
    signin(page, center['karim'])
    assert 'Linked to a makeup' in page.get(f'/attendance/{lesson}').data.decode()


def test_unknown_student_or_status_saves_nothing(center):
    url, lesson = center['url'], center['lesson']
    store = AttendanceStore(url, center['center'])
    with pytest.raises(RosterError):
        store.save(lesson, {center['students'][0]: 'present', uuid4(): 'present'}, center['owner'])
    with pytest.raises(RosterError):
        store.save(lesson, {center['students'][0]: 'late'}, center['owner'])
    assert statuses(url, lesson) == {}
    client = center['app'].test_client()
    signin(client, center['karim'])
    bad = client.post(f'/attendance/{lesson}', data=roster_form(client, lesson, {uuid4(): 'present'}))
    assert bad.status_code == 422 and statuses(url, lesson) == {}


def test_billing_staff_cannot_take_attendance(center):
    client = center['app'].test_client()
    signin(client, center['nadine'])
    assert client.get('/attendance').status_code == 403
    assert client.get(f"/attendance/{center['lesson']}").status_code == 403
    assert client.get(f"/students/{center['students'][0]}/attendance").status_code == 403


def test_other_center_cannot_see_or_save_the_roster(center):
    client = center['app'].test_client()
    signin(client, center['other'])
    lesson, student = center['lesson'], center['students'][0]
    assert client.get(f'/attendance/{lesson}').status_code == 404
    assert client.get(f'/students/{student}/attendance').status_code == 404
    token = csrf(client, '/attendance')
    assert client.post(f'/attendance/{lesson}', data={'csrf': token, f'status_{student}': 'absent'}).status_code == 404
    assert statuses(center['url'], lesson) == {}


def test_lesson_list_shows_progress(center):
    url, lesson = center['url'], center['lesson']
    AttendanceStore(url, center['center']).save(lesson, {center['students'][0]: 'present'}, center['owner'])
    sessions = AttendanceStore(url, center['center']).sessions(days_back=0, days_ahead=21)
    row = next(s for s in sessions if s['occurrence_id'] == lesson)
    assert (row['roster_size'], row['marked']) == (20, 1)
    client = center['app'].test_client()
    signin(client, center['karim'])
    listing = client.get('/attendance').data.decode()
    assert 'Bio Tuesday' in listing and '1 of 20 marked' in listing


def test_history_lists_lessons_with_status(center):
    url, lesson = center['url'], center['lesson']
    sid = center['students'][1]
    AttendanceStore(url, center['center']).save(lesson, {sid: 'present'}, center['owner'])
    data = AttendanceStore(url, center['center']).history(sid)
    assert data['summary']['present'] >= 0 and data['student']['first_name'] == 'S01'
    assert AttendanceStore(url, center['center']).history(uuid4()) is None


def test_td32_practice_roster_has_20_unmarked_and_resets(center):
    url = center['url']
    client = center['app'].test_client()
    signin(client, center['owner_name'])
    token = csrf(client, '/attendance')
    first = client.post('/attendance/practice', data={'csrf': token})
    assert first.status_code == 302
    page = client.get(first.headers['Location']).data.decode()
    assert page.count('value="unmarked" checked') == 20 and 'Practice roster (usability test)' in page
    lesson = first.headers['Location'].rstrip('/').split('/')[-1].split('?')[0]
    with psycopg.connect(url) as conn:
        sid = conn.execute('SELECT student_id FROM enrollments e JOIN classes c ON c.id = e.class_id '
                           'WHERE c.name = %s AND c.center_id = %s LIMIT 1',
                           ('Practice roster (usability test)', center['center'])).fetchone()[0]
    client.post(f'/attendance/{lesson}', data=roster_form(client, lesson, {sid: 'present'}))
    assert len(statuses(url, lesson)) == 1
    again = client.post('/attendance/practice', data={'csrf': csrf(client, '/attendance')})
    assert again.headers['Location'] == first.headers['Location'] and statuses(url, lesson) == {}
    with psycopg.connect(url) as conn:                                       # no duplicates on second press
        assert conn.execute('SELECT count(*) FROM classes WHERE center_id=%s AND name=%s',
                            (center['center'], 'Practice roster (usability test)')).fetchone()[0] == 1
    karim = center['app'].test_client()
    signin(karim, center['karim'])
    assert karim.post('/attendance/practice', data={'csrf': csrf(karim, '/attendance')}).status_code == 403
