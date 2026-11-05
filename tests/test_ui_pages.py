"""The staff UI screens: role-appropriate navigation, scoping and graceful failure."""
import psycopg
from tutordesk_app import create_app
from test_auth import MemoryStaff,signin
from test_center_scope import center_setup  # noqa: F401  (pytest fixture)


def client_for(app,auth,username,role):
    auth.add(username,role)
    client=app.test_client()
    signin(client,username)
    return client


def test_owner_reaches_every_screen(center_setup):
    app,auth,_=center_setup
    client=client_for(app,auth,'ui.owner','owner_manager')
    page=client.get('/workspace')
    assert page.status_code==200
    for label in (b'Classes',b'Enrollment',b'Families',b'Billing',b'Staff'):
        assert label in page.data
    for path in ('/classes','/enrollment','/families','/billing','/staff'):
        assert client.get(path).status_code==200,path


def test_attendance_staff_get_no_financial_figures_or_edits(center_setup):
    app,auth,_=center_setup
    client=client_for(app,auth,'ui.attend','attendance_staff')
    page=client.get('/workspace')
    assert b'families overdue' not in page.data and b'/billing' not in page.data
    families=client.get('/families')
    assert families.status_code==200 and b'data-edit' not in families.data and b'/billing' not in families.data


def test_billing_staff_see_balances_but_no_enrollment_link(center_setup):
    app,auth,_=center_setup
    client=client_for(app,auth,'ui.bill','billing_staff')
    page=client.get('/workspace')
    assert b'families overdue' in page.data and b'href="/enrollment"' not in page.data


def test_new_screens_never_show_another_center(center_setup):
    app,auth,_=center_setup
    client=client_for(app,auth,'ui.scope','owner_manager')
    for path in ('/workspace','/families','/classes','/billing'):
        assert b'B-private' not in client.get(path).data,path


def test_workspace_survives_a_database_outage():
    auth=MemoryStaff()
    def broken(url,center):
        class Down:
            def availability(self):raise psycopg.OperationalError('private detail')
        return Down()
    app=create_app({'TESTING':True,'AUTH_REPOSITORY':auth,'CENTER_REPOSITORY_FACTORY':broken})
    client=client_for(app,auth,'ui.down','owner_manager')
    page=client.get('/workspace')
    assert page.status_code==200 and b'unavailable' in page.data and b'private detail' not in page.data


def test_errors_are_pages_for_people_and_json_for_the_api(center_setup):
    app,auth,_=center_setup
    client=client_for(app,auth,'ui.err','attendance_staff')
    denied=client.get('/billing')
    assert denied.status_code==403 and b'Not available for your sign-in' in denied.data
    api=client.get('/api/payments')
    assert api.status_code==403 and api.is_json
    assert client.get('/no-such-page').status_code==404
