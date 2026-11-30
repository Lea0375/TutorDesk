"""TD-39 queries against real PostgreSQL: a family sees only its own children and confirmed classes,
including when another family in the SAME center is asked for by ID."""
import os
from datetime import time
from uuid import uuid4
import pytest
from tutordesk_app.family_portal import FamilyPortalStore
from billing_fixtures import cleanup, make_center, staff_repo

pytestmark = pytest.mark.skipif(not os.getenv('DATABASE_URL'), reason='Requires real PostgreSQL with the team migrations.')


@pytest.fixture
def data():
    url = os.environ['DATABASE_URL']
    repo = staff_repo(url)
    made = []
    try:
        a = make_center(repo, 'A'); made.append(a['center'])
        b = make_center(repo, 'B'); made.append(b['center'])
        sibling, sibling_student, sibling_enrollment = uuid4(), uuid4(), uuid4()
        with repo.connect() as conn:       # a second family in center A
            conn.execute("INSERT INTO families(id,center_id,parent_name,phone) VALUES(%s,%s,'Other A','71')", (sibling, a['center']))
            conn.execute("INSERT INTO students(id,center_id,family_id,first_name,last_name) VALUES(%s,%s,%s,'Joe','X')",
                         (sibling_student, a['center'], sibling))
            conn.execute('''INSERT INTO enrollments(id,center_id,class_id,student_id,tuition_currency,tuition_amount)
                VALUES(%s,%s,%s,%s,'USD',50)''', (sibling_enrollment, a['center'], a['cls'], sibling_student))
            conn.execute("UPDATE enrollments SET status='withdrawn',ended_on=enrolled_on WHERE id=%s", (a['lbp_enrollment'],))
        yield url, a, b, dict(family=sibling, student=sibling_student, enrollment=sibling_enrollment)
    finally:
        cleanup(repo, made)


def test_family_sees_own_children_and_confirmed_classes(data):
    url, a, _, _ = data
    store = FamilyPortalStore(url, a['center'], a['family'])
    assert [c['first_name'] for c in store.children()] == ['Sara']
    rows = store.enrollments()
    assert [(r['class_name'], r['weekday'], r['start_time'], r['end_time']) for r in rows] == \
        [('Math GS', 2, time(16), time(17, 30))]                 # withdrawn Arabic Bac not listed


def test_same_center_other_family_is_invisible(data):
    url, a, _, sibling = data
    store = FamilyPortalStore(url, a['center'], a['family'])
    assert store.enrollments(student_id=sibling['student']) == []
    assert store.enrollments(enrollment_id=sibling['enrollment']) == []
    assert all(c['id'] != sibling['student'] for c in store.children())


def test_other_center_is_invisible_even_with_its_family_id(data):
    url, a, b, _ = data
    wrong_center = FamilyPortalStore(url, a['center'], b['family'])
    assert wrong_center.children() == [] and wrong_center.enrollments() == []
    assert FamilyPortalStore(url, a['center'], a['family']).enrollments(enrollment_id=b['enrollment']) == []
