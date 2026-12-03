"""TD-39 family dashboard. TD-38 (family sign-in) is Ralph's; these tests stand in a
minimal family session that follows the agreed contract: g.family is set only for a
valid family session. See TD39_FOR_RALPH.md.

AC1 After family sign-in, only that family's children with class name, day and time.
AC2 No children or enrollments -> clear empty state.
AC3 Another family's student or enrollment ID (same center or not) -> denied, no contents.
AC4 Family accounts cannot open staff pages or change anything (read-only).
AC5 Signing out prevents further dashboard access.
"""
from copy import deepcopy
from datetime import time
from uuid import UUID, uuid4
import pytest
from flask import g, session
from tutordesk_app import create_app
from tutordesk_app.family_portal import init_family_portal
from test_auth import MemoryStaff, signin

CENTER_A, CENTER_B = uuid4(), uuid4()


class FakePortal:
    def __init__(self):
        self.families = {}       # family_id -> dict(center, name)
        self.students = []       # dict(id, center, family, first_name, last_name)
        self.enrollments = []    # dict(id, center, student, class_name, weekday, start_time, end_time, status)
        self.calls = []

    def family(self, center, name, children=()):
        family_id = uuid4()
        self.families[family_id] = dict(center=center, name=name)
        for first, classes in children:
            student = dict(id=uuid4(), center=center, family=family_id, first_name=first, last_name=name.split()[-1])
            self.students.append(student)
            for class_name, weekday, start, end, status in classes:
                self.enrollments.append(dict(id=uuid4(), center=center, student=student['id'], class_name=class_name,
                                             weekday=weekday, start_time=start, end_time=end, status=status))
        return family_id

    def factory(self, url, center_id, family_id):
        state = self
        center_id, family_id = UUID(str(center_id)), UUID(str(family_id))     # like FamilyPortalStore
        state.calls.append((center_id, family_id))

        class Bound:
            def children(self):
                return [dict(id=s['id'], first_name=s['first_name'], last_name=s['last_name'])
                        for s in state.students if s['center'] == center_id and s['family'] == family_id]

            def enrollments(self, student_id=None, enrollment_id=None):
                mine = {s['id'] for s in state.students if s['center'] == center_id and s['family'] == family_id}
                rows = [deepcopy(e) for e in state.enrollments if e['center'] == center_id and e['student'] in mine
                        and e['status'] == 'confirmed' and (student_id is None or e['student'] == student_id)
                        and (enrollment_id is None or e['id'] == enrollment_id)]
                return [dict(id=e['id'], student_id=e['student'], class_name=e['class_name'], weekday=e['weekday'],
                             start_time=e['start_time'], end_time=e['end_time']) for e in rows]
        return Bound()


@pytest.fixture
def setup():
    portal = FakePortal()
    haddad = portal.family(CENTER_A, 'Maya Haddad', [
        ('Karim', [('Math GS', 2, time(16), time(17, 30), 'confirmed'), ('Old Physics', 1, time(9), time(10), 'withdrawn')]),
        ('Lina', [('Français 3e', 4, time(15), time(16), 'confirmed')])])
    khoury = portal.family(CENTER_A, 'Rami Khoury', [('Joe', [('Chimie', 3, time(17), time(18), 'confirmed')])])
    empty = portal.family(CENTER_A, 'Nadine Saliba')
    foreign = portal.family(CENTER_B, 'Other Center', [('Zed', [('Secret B', 0, time(8), time(9), 'confirmed')])])
    auth = MemoryStaff()
    app = create_app({'TESTING': True, 'AUTH_REPOSITORY': auth, 'FAMILY_PORTAL_STORE_FACTORY': portal.factory})
    init_family_portal(app)

    @app.before_request
    def stand_in_family_session():          # what TD-38 will do for a real family session
        family_id = session.get('test_family')
        if family_id and family_id in {str(k) for k in portal.families}:
            row = portal.families[next(k for k in portal.families if str(k) == family_id)]
            g.family = dict(family_id=family_id, center_id=row['center'], parent_name=row['name'])

    return app, portal, dict(haddad=haddad, khoury=khoury, empty=empty, foreign=foreign)


def family_client(app, family_id):
    client = app.test_client()
    with client.session_transaction() as s:
        s['test_family'] = str(family_id)
    return client


def student(portal, first):
    return next(s for s in portal.students if s['first_name'] == first)


def enrollment(portal, class_name):
    return next(e for e in portal.enrollments if e['class_name'] == class_name)


def test_ac1_dashboard_lists_only_this_familys_children_and_classes(setup):
    app, portal, ids = setup
    page = family_client(app, ids['haddad']).get('/family/')
    assert page.status_code == 200
    text = page.data.decode()
    assert 'Welcome, Maya</h1>' in text
    assert 'Maya Haddad' in text
    assert 'Karim Haddad' in text and 'Lina Haddad' in text
    assert 'Math GS' in text and 'Tuesday' in text and '16:00–17:30' in text
    assert 'Français 3e' in text and 'Thursday' in text and '15:00–16:00' in text
    assert 'Old Physics' not in text                              # withdrawn enrollment not shown
    for other in ('Joe', 'Chimie', 'Zed', 'Secret B', 'Rami Khoury'):
        assert other not in text
    assert portal.calls[-1] == (CENTER_A, ids['haddad'])
    assert page.headers['Cache-Control'] == 'no-store'


def test_ac1_dashboard_in_arabic_is_rtl(setup):
    app, _, ids = setup
    client = family_client(app, ids['haddad'])
    page = client.get('/family/?lang=ar')
    assert b'dir="rtl"' in page.data and 'الثلاثاء'.encode() in page.data and 'عائلتي'.encode() in page.data


def test_ac2_family_without_children_sees_empty_state(setup):
    app, _, ids = setup
    page = family_client(app, ids['empty']).get('/family/')
    assert page.status_code == 200 and b'data-empty' in page.data
    assert b'No children or enrollments are linked to your family yet' in page.data


def test_ac2_child_without_classes_sees_empty_state(setup):
    app, portal, ids = setup
    portal.students.append(dict(id=uuid4(), center=CENTER_A, family=ids['empty'], first_name='Tia', last_name='Saliba'))
    page = family_client(app, ids['empty']).get('/family/')
    assert b'Tia Saliba' in page.data and b'Not enrolled in any class yet.' in page.data


@pytest.mark.parametrize('kind,target', [('children', 'Joe'), ('children', 'Zed'),
                                         ('enrollments', 'Chimie'), ('enrollments', 'Secret B')])
def test_ac3_other_familys_ids_are_denied_without_contents(setup, kind, target):
    app, portal, ids = setup
    identity = student(portal, target)['id'] if kind == 'children' else enrollment(portal, target)['id']
    page = family_client(app, ids['haddad']).get(f'/family/{kind}/{identity}')
    assert page.status_code == 404
    text = page.data.decode()
    for leak in ('Joe', 'Chimie', 'Zed', 'Secret B', 'Khoury', 'Other Center'):
        assert leak not in text


def test_own_child_and_enrollment_pages_work(setup):
    app, portal, ids = setup
    client = family_client(app, ids['haddad'])
    page = client.get(f'/family/children/{student(portal, "Karim")["id"]}')
    assert page.status_code == 200 and b'Math GS' in page.data and b'Lina' not in page.data
    page = client.get(f'/family/enrollments/{enrollment(portal, "Français 3e")["id"]}')
    assert page.status_code == 200 and 'Français 3e'.encode() in page.data
    withdrawn = enrollment(portal, 'Old Physics')['id']
    assert client.get(f'/family/enrollments/{withdrawn}').status_code == 404


@pytest.mark.parametrize('path', ['/workspace', '/families', '/classes', '/billing', '/enrollment', '/staff',
                                  '/api/payments', '/api/enrollments'])
def test_ac4_family_session_cannot_open_staff_pages(setup, path):
    app, _, ids = setup
    response = family_client(app, ids['haddad']).get(path)
    assert response.status_code in (302, 401, 403) and b'Karim' not in response.data
    if response.status_code == 302:
        assert '/login' in response.headers['Location']


@pytest.mark.parametrize('method', ['post', 'put', 'patch', 'delete'])
def test_ac4_dashboard_is_read_only(setup, method):
    app, portal, ids = setup
    client = family_client(app, ids['haddad'])
    for path in ('/family/', f'/family/children/{student(portal, "Karim")["id"]}',
                 f'/family/enrollments/{enrollment(portal, "Math GS")["id"]}'):
        assert getattr(client, method)(path).status_code == 405


def test_ac4_only_get_routes_are_registered(setup):
    app, _, _ = setup
    for rule in app.url_map.iter_rules():
        if rule.endpoint.startswith('family_portal.'):
            assert rule.methods <= {'GET', 'HEAD', 'OPTIONS'}, rule


def test_ac4_staff_session_alone_cannot_open_the_dashboard(setup):
    app, _, _ = setup
    client = app.test_client()
    signin(client, 'owner')
    assert client.get('/family/').status_code == 302


def test_ac5_after_sign_out_the_dashboard_is_closed(setup):
    app, _, ids = setup
    client = family_client(app, ids['haddad'])
    assert client.get('/family/').status_code == 200
    with client.session_transaction() as s:
        s.pop('test_family')                  # what TD-38's sign-out does to the family session
    response = client.get('/family/')
    assert response.status_code == 302 and b'Karim' not in response.data


def test_unknown_family_session_gets_nothing(setup):
    app, _, _ = setup
    response = family_client(app, uuid4()).get('/family/')
    assert response.status_code == 302


def test_main_app_registers_portal_but_requires_family_authentication():
    app = create_app({'TESTING': True, 'AUTH_REPOSITORY': MemoryStaff()})
    assert any(rule.endpoint.startswith('family_portal.') for rule in app.url_map.iter_rules())
    response=app.test_client().get('/family/')
    assert response.status_code==302 and response.location.endswith('/family/login')
