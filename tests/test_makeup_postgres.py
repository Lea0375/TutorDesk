"""TD-16 acceptance and real concurrent booking checks. Uses a disposable PostgreSQL DB."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import uuid4
import psycopg
import pytest
from tutordesk_app.makeup_store import MakeupStore

pytestmark = pytest.mark.skipif(not os.getenv('DATABASE_URL'), reason='Requires PostgreSQL with migrations 001–008.')


@pytest.fixture
def booking():
    url = os.environ['DATABASE_URL']
    center, foreign, family, source, target, missed, destination = [uuid4() for _ in range(7)]
    students = [uuid4(), uuid4()]
    absences = [uuid4(), uuid4()]
    now = datetime.now(timezone.utc)
    with psycopg.connect(url) as conn:
        conn.execute("INSERT INTO centers(id,name) VALUES(%s,'TD16 test'),(%s,'Other center')", (center, foreign))
        conn.execute("INSERT INTO families(id,center_id,parent_name,phone) VALUES(%s,%s,'Maya','71111111')", (family, center))
        for student in students:
            conn.execute("INSERT INTO students(id,center_id,family_id,first_name,last_name) VALUES(%s,%s,%s,'Karim','Test')", (student, center, family))
        for identity, name in ((source, 'Source'), (target, 'Destination')):
            conn.execute('''INSERT INTO classes(id,center_id,name,subject,level,max_enrollment,weekday,start_time,end_time,start_date)
                VALUES(%s,%s,%s,' Math ',' Grade 9 ',1,1,'10:00','11:00',CURRENT_DATE-10)''', (identity, center, name))
        for identity, cls, start in ((missed, source, now-timedelta(days=2)), (destination, target, now+timedelta(days=2))):
            conn.execute('''INSERT INTO class_occurrences(id,center_id,class_id,starts_at,ends_at)
                VALUES(%s,%s,%s,%s,%s)''', (identity, center, cls, start, start+timedelta(hours=1)))
        for absence, student in zip(absences, students):
            conn.execute("INSERT INTO attendance(id,center_id,occurrence_id,student_id,status) VALUES(%s,%s,%s,%s,'absent')", (absence, center, missed, student))
    data = dict(url=url, center=center, foreign=foreign, target=target, destination=destination,
                absences=absences, students=students, store=MakeupStore(url, center))
    try:
        yield data
    finally:
        with psycopg.connect(url) as conn:
            for table in ('makeups','attendance','enrollments','class_occurrences','classes','students','families'):
                conn.execute(f'DELETE FROM {table} WHERE center_id=%s', (center,))
            conn.execute('DELETE FROM centers WHERE id IN (%s,%s)', (center, foreign))


def test_tc31_booked_link_history_and_availability(booking):
    d = booking
    result = d['store'].book(d['absences'][0], d['destination'])
    assert result['outcome'] == 'booked'
    details = d['store'].details(d['absences'][0])
    assert details['history'][0]['id'] == result['makeup_id']
    assert details['history'][0]['class_name'] == 'Destination'
    with psycopg.connect(d['url']) as conn:
        row = conn.execute('SELECT missed_attendance_id,student_id,status::text FROM makeups WHERE id=%s', (result['makeup_id'],)).fetchone()
        assert row == (d['absences'][0], d['students'][0], 'booked')
        assert conn.execute('SELECT available_places FROM get_occurrence_availability(%s,%s)', (d['center'], d['destination'])).fetchone()[0] == 0


def test_tc33_full_remains_pending_and_can_later_book(booking):
    d = booking
    first = d['store'].book(d['absences'][0], d['destination'])
    pending = d['store'].book(d['absences'][1], d['destination'])
    assert pending['outcome'] == 'pending'
    with psycopg.connect(d['url']) as conn:
        assert conn.execute('SELECT status::text,makeup_occurrence_id FROM makeups WHERE id=%s', (pending['makeup_id'],)).fetchone() == ('pending', None)
        conn.execute("UPDATE makeups SET status='cancelled' WHERE id=%s", (first['makeup_id'],))
    booked = d['store'].book(d['absences'][1], d['destination'])
    assert booked == dict(outcome='booked', makeup_id=pending['makeup_id'])


def test_tc34_retry_returns_existing_even_with_another_destination(booking):
    d = booking
    first = d['store'].book(d['absences'][0], d['destination'])
    retry = d['store'].book(d['absences'][0], uuid4())
    assert retry == dict(outcome='existing', makeup_id=first['makeup_id'])
    assert len(d['store'].details(d['absences'][0])['history']) == 1


@pytest.mark.parametrize('change', ["subject='Physics'", "subject=NULL", "level='Grade 8'", "bac_track='life_sciences'"])
def test_incompatible_destination_does_not_book(booking, change):
    d = booking
    with psycopg.connect(d['url']) as conn:
        conn.execute(f'UPDATE classes SET {change} WHERE id=%s', (d['target'],))
    assert d['store'].details(d['absences'][0])['candidates'] == []
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        d['store'].book(d['absences'][0], d['destination'])
    assert d['store'].details(d['absences'][0])['history'] == []


@pytest.mark.parametrize('status', ['present','unmarked'])
def test_only_absent_is_eligible(booking, status):
    d = booking
    with psycopg.connect(d['url']) as conn:
        conn.execute('UPDATE attendance SET status=%s WHERE id=%s', (status, d['absences'][0]))
    assert d['store'].details(d['absences'][0]) is None
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        d['store'].book(d['absences'][0], d['destination'])


def test_cross_center_ids_do_not_return_or_change_records(booking):
    d = booking
    other = MakeupStore(d['url'], d['foreign'])
    assert other.absences() == []
    assert other.details(d['absences'][0]) is None
    with pytest.raises(psycopg.errors.NoDataFound):
        other.book(d['absences'][0], d['destination'])
    with pytest.raises(psycopg.errors.NoDataFound):
        d['store'].book(d['absences'][0], uuid4())
    assert d['store'].details(d['absences'][0])['history'] == []


@pytest.mark.parametrize('change', ["status='cancelled'", "starts_at=now()-interval '1 hour', ends_at=now()+interval '1 hour'"])
def test_started_or_cancelled_occurrence_is_not_offered(booking, change):
    d = booking
    with psycopg.connect(d['url']) as conn:
        conn.execute(f'UPDATE class_occurrences SET {change} WHERE id=%s', (d['destination'],))
    assert d['store'].details(d['absences'][0])['candidates'] == []
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        d['store'].book(d['absences'][0], d['destination'])


def test_completed_consumes_entitlement(booking):
    d = booking
    first = d['store'].book(d['absences'][0], d['destination'])
    with psycopg.connect(d['url']) as conn:
        conn.execute("UPDATE makeups SET status='completed' WHERE id=%s", (first['makeup_id'],))
    assert d['store'].book(d['absences'][0], d['destination'])['outcome'] == 'existing'


@pytest.mark.parametrize('same_absence', [False, True])
def test_simultaneous_confirmations_protect_capacity_and_entitlement(booking, same_absence):
    d = booking
    barrier = Barrier(2)
    def confirm(absence):
        barrier.wait(timeout=10)
        return d['store'].book(absence, d['destination'])
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(confirm, [d['absences'][0], d['absences'][0 if same_absence else 1]]))
    assert sorted(r['outcome'] for r in results) == ['booked', 'existing' if same_absence else 'pending']
    with psycopg.connect(d['url']) as conn:
        assert conn.execute("SELECT count(*) FROM makeups WHERE center_id=%s AND status='booked'", (d['center'],)).fetchone()[0] == 1
    if same_absence:
        assert results[0]['makeup_id'] == results[1]['makeup_id']
