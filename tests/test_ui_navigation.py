"""Shared navigation must preserve role visibility, identity and form contracts."""
from uuid import uuid4
from tutordesk_app import create_app
from test_auth import MemoryStaff, signin
from test_center_scope import FakeCenters


def setup_ui():
    staff = MemoryStaff()
    staff.owner['full_name'] = 'Maya Haddad'
    centers = FakeCenters(staff.center, uuid4())
    app = create_app({'TESTING': True, 'AUTH_REPOSITORY': staff, 'CENTER_REPOSITORY_FACTORY': centers.factory})
    return app, staff


def test_greeting_uses_first_name_and_header_retains_full_identity():
    app, _ = setup_ui()
    client = app.test_client()
    signin(client, 'owner')
    page = client.get('/workspace').get_data(as_text=True)
    assert 'Welcome, Maya</h1>' in page
    assert 'Welcome, Maya Haddad' not in page
    assert 'Maya Haddad' in page
    menu = page.split('class="menu"', 1)[1].split('</nav>', 1)[0]
    assert menu.index('/workspace') < menu.index('/makeups')


def test_detail_back_links_do_not_depend_on_referrer_or_browser_history():
    app, _ = setup_ui()
    client = app.test_client()
    signin(client, 'attendance')
    page = client.get('/enrollment', headers={'Referer': 'https://untrusted.example/'}).get_data(as_text=True)
    back = page.split('class="back-link"', 1)[1].split('</a>', 1)[0]
    assert 'href="/workspace"' in back
    assert 'untrusted.example' not in page
    assert 'name="submission_id"' in page and 'data-save-kind="enrollment"' in page
    assert 'data-session-filters' in page


def test_navigation_keeps_billing_and_staff_out_of_attendance_menu():
    app, _ = setup_ui()
    client = app.test_client()
    signin(client, 'attendance')
    page = client.get('/workspace').get_data(as_text=True)
    assert 'href="/billing"' not in page and 'href="/staff"' not in page
    assert 'href="/makeups"' in page
    assert client.get('/billing').status_code == 403
    assert client.get('/staff').status_code == 403


def test_assets_are_served_and_search_does_not_attach_to_forms():
    app, _ = setup_ui()
    client = app.test_client()
    assert client.get('/static/ui.css').status_code == 200
    assert client.get('/static/ui.js').status_code == 200
    signin(client, 'owner')
    assert 'role="search"' in client.get('/classes').get_data(as_text=True)
    assert 'data-searchable="false"' in client.get('/enrollment').get_data(as_text=True)


def test_account_and_help_require_a_real_session_and_cannot_switch_roles():
    app, staff = setup_ui()
    client = app.test_client()
    assert client.get('/account').status_code == 401
    assert client.get('/help').status_code == 401
    signin(client, 'attendance')
    page = client.get('/account?center_id=forged&role=owner_manager')
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert 'Center A' in text and 'Attendance staff' in text
    assert 'name="role"' not in text and '/demo/manager' not in text
    assert client.get('/staff').status_code == 403
    assert client.get('/help').status_code == 200
    assert page.headers['Cache-Control'] == 'no-store'


def test_public_signin_does_not_offer_role_bypasses_or_email_codes():
    app, _ = setup_ui()
    for path in ('/', '/login', '/family/login'):
        page = app.test_client().get(path)
        assert page.status_code == 200
        text = page.get_data(as_text=True)
        assert '/demo/manager' not in text
        assert 'name="audience"' not in text
        assert 'name="role"' not in text
    assert b'name="password"' in app.test_client().get('/login').data


def test_class_pagination_keeps_filters_and_links_to_bounded_schedule():
    from datetime import datetime, timezone, time, timedelta
    from uuid import uuid4
    staff = MemoryStaff()
    records = []
    ids = [uuid4() for _ in range(8)]
    for index, identity in enumerate(ids):
        for lesson in range(14):
            records.append(dict(class_id=identity, class_name=f'Course {index}', occurrence_id=uuid4(),
                starts_at=datetime.now(timezone.utc)+timedelta(days=lesson+1), timezone='Asia/Beirut',
                weekday=1,start_time=time(10),end_time=time(11),status='scheduled',max_enrollment=10,available_places=8))
    class Bound:
        def availability(self): return records
    app=create_app({'TESTING':True,'AUTH_REPOSITORY':staff,'CENTER_REPOSITORY_FACTORY':lambda *_:Bound()})
    client=app.test_client();signin(client,'owner')
    first=client.get('/classes').get_data(as_text=True)
    assert 'Course 0' in first and 'Course 6' not in first
    assert 'page=2' in first
    second=client.get('/classes?page=2').get_data(as_text=True)
    assert 'Course 6' in second and 'Course 0' not in second
    filtered=client.get('/classes?q=Course+7&page=2').get_data(as_text=True)
    assert 'Course 7' in filtered and 'Course 6' not in filtered
    schedule=client.get(f'/classes/{ids[0]}/sessions').get_data(as_text=True)
    assert 'Page 1 of 2' in schedule and 'page=2' in schedule
    assert client.get(f'/classes/{uuid4()}/sessions').status_code == 404
    assert client.get('/classes?page=bad').status_code == 400
