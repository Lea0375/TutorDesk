"""TD-17 lost-reply/restart, rollback, in-flight reconciliation and concurrent retry checks."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
import os
import psycopg
import pytest
from tutordesk_app.center_store import CenterRepository
from tutordesk_app.class_store import ClassStore
from tutordesk_app.recovery_store import RecoveryStore
from test_makeup_postgres import booking

pytestmark=pytest.mark.skipif(not os.getenv('DATABASE_URL'),reason='Requires PostgreSQL with migration 009.')


def enrollment(d,submission):
    return dict(submission_id=submission,occurrence_id=d['destination'],first_name='New',last_name='Student',
                parent_name='Maya',phone='71111111',email='',tuition_amount='100',currency='USD',language='en')


def class_values():
    return dict(name='Recovered class',subject='Math',level='Grade 9',max_enrollment='20',weekday='1',
                start_time='16:00',end_time='17:00',start_date='2027-01-01',end_date='2027-01-31')


def test_tc14_committed_enrollment_recovered_after_restart_without_duplicate(booking):
    d=booking; submission=uuid4(); fields=enrollment(d,submission)
    # Discard the first repository instance, as if the app/reply disappeared after commit.
    first=CenterRepository(d['url'],d['center']).enroll(fields)
    recovered=RecoveryStore(d['url'],d['center']).reconcile('enrollment',submission)
    assert recovered==dict(state='saved',record_id=first)
    assert CenterRepository(d['url'],d['center']).enroll(fields)==first
    with psycopg.connect(d['url']) as conn:
        assert conn.execute('SELECT count(*) FROM enrollments WHERE center_id=%s',(d['center'],)).fetchone()[0]==1
        assert conn.execute("SELECT count(*) FROM students WHERE center_id=%s AND first_name='New'",(d['center'],)).fetchone()[0]==1


def test_tc24_class_recovery_preserves_one_class_and_its_sessions(booking):
    d=booking; submission=uuid4()
    first,created=ClassStore(d['url'],d['center']).create_class(submission,class_values())
    assert created
    recovered=RecoveryStore(d['url'],d['center']).reconcile('class',submission)
    assert recovered==dict(state='saved',record_id=first['id'])
    retry,created=ClassStore(d['url'],d['center']).create_class(submission,class_values())
    assert not created and retry['id']==first['id'] and retry['sessions']==first['sessions']>0


def test_not_saved_can_retry_and_other_center_cannot_find_saved_record(booking):
    d=booking; submission=uuid4()
    recovery=RecoveryStore(d['url'],d['center'])
    assert recovery.reconcile('class',submission)==dict(state='retry',record_id=None)
    ClassStore(d['url'],d['center']).create_class(submission,class_values())
    assert RecoveryStore(d['url'],d['foreign']).reconcile('class',submission)==dict(state='retry',record_id=None)


@pytest.mark.parametrize('kind',['class','enrollment'])
def test_running_transaction_is_unconfirmed_until_commit_or_rollback(booking,kind):
    d=booking; submission=uuid4()
    recovery=RecoveryStore(d['url'],d['center'])
    with psycopg.connect(d['url']) as blocker:
        blocker.execute('SELECT td17_lock_submission(%s,%s,%s)',(d['center'],kind,submission))
        assert recovery.reconcile(kind,submission)==dict(state='unconfirmed',record_id=None)
        blocker.rollback()
    assert recovery.reconcile(kind,submission)==dict(state='retry',record_id=None)


@pytest.mark.parametrize('kind',['class','enrollment'])
def test_concurrent_same_submission_has_one_result(booking,kind):
    d=booking; submission=uuid4(); barrier=Barrier(2)
    def save(_):
        barrier.wait(timeout=10)
        if kind=='class':
            return ClassStore(d['url'],d['center']).create_class(submission,class_values())[0]['id']
        return CenterRepository(d['url'],d['center']).enroll(enrollment(d,submission))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(save,range(2)))
    assert results[0]==results[1]
    assert RecoveryStore(d['url'],d['center']).reconcile(kind,submission)['record_id']==results[0]
