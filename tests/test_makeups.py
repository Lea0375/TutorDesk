from datetime import datetime, timezone
from uuid import uuid4
import pytest
from tutordesk_app import create_app
from test_auth import MemoryStaff, signin, csrf


class MemoryMakeups:
    def __init__(self):
        self.center = None
        self.identity = uuid4()
        self.destination = uuid4()
        self.calls = []
        self.history = []
        self.outcome = 'booked'
        self.full = False

    def __call__(self, url, center):
        self.center = center
        return self

    def absences(self):
        return [dict(id=self.identity, first_name='Karim', last_name='Haddad', class_name='Math',
                     starts_at=datetime.now(timezone.utc), makeup_status=None)]

    def details(self, identity):
        if identity != self.identity:
            return None
        return dict(absence=self.absences()[0], history=self.history,
                    candidates=[dict(occurrence_id=self.destination, class_name='Math B',
                                     starts_at=datetime.now(timezone.utc), available_places=0 if self.full else 1)])

    def book(self, identity, destination):
        self.calls.append((identity, destination))
        return dict(outcome=self.outcome, makeup_id=uuid4())


@pytest.fixture
def makeup_app():
    staff = MemoryStaff()
    db = MemoryMakeups()
    app = create_app(dict(TESTING=True, AUTH_REPOSITORY=staff, MAKEUP_STORE_FACTORY=db))
    return app, staff, db


def test_booking_links_to_absence_and_uses_session_center(makeup_app):
    app, staff, db = makeup_app
    client = app.test_client()
    signin(client, 'attendance')
    path = f'/makeups/absence/{db.identity}'
    token = csrf(client, path)
    response = client.post(path, data=dict(csrf=token, occurrence_id=str(db.destination)), follow_redirects=True)
    assert response.status_code == 200 and b'Makeup booked and linked' in response.data
    assert db.calls == [(db.identity, db.destination)]
    assert db.center == staff.center


def test_full_shows_pending_and_does_not_offer_full_destination(makeup_app):
    app, _, db = makeup_app
    db.full = True
    db.outcome = 'pending'
    client = app.test_client()
    signin(client, 'owner')
    path = f'/makeups/absence/{db.identity}'
    page = client.get(path)
    assert b'No compatible upcoming lesson has space' in page.data
    assert b'<option' not in page.data
    response = client.post(path, data=dict(csrf=csrf(client, path)), follow_redirects=True)
    assert b'No seat has been reserved' in response.data


def test_existing_booking_is_shown_in_history(makeup_app):
    app, _, db = makeup_app
    db.history = [dict(id=uuid4(), status='booked', class_name='Math B', starts_at='2027-01-10')]
    client = app.test_client()
    signin(client, 'owner')
    response = client.get(f'/makeups/absence/{db.identity}')
    assert b'Math B' in response.data and b'Confirm makeup' not in response.data


def test_access_csrf_and_foreign_ids(makeup_app):
    app, _, db = makeup_app
    client = app.test_client()
    assert client.get('/makeups').status_code == 302
    signin(client, 'billing')
    assert client.get('/makeups').status_code == 403
    client = app.test_client()
    signin(client, 'attendance')
    assert client.get(f'/makeups/absence/{uuid4()}').status_code == 404
    path = f'/makeups/absence/{db.identity}'
    assert client.post(path, data=dict(occurrence_id=str(db.destination))).status_code == 403
    assert client.post(path, data=dict(csrf=csrf(client, path), occurrence_id='bad')).status_code == 422
    assert client.post(path, data=dict(csrf=csrf(client, path), center_id=str(uuid4()))).status_code == 400
    assert db.calls == []
