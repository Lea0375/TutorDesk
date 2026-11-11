"""TD-13 against real PostgreSQL (migrations 001+). Runs in CI where DATABASE_URL is set."""
import os
from uuid import uuid4
import psycopg
import pytest
from werkzeug.security import generate_password_hash
from tutordesk_app import create_app
from tutordesk_app.auth_store import StaffRepository
from tutordesk_app.family_store import FamilyStore
from test_auth import PASSWORD, csrf, signin

pytestmark = pytest.mark.skipif(not os.getenv('DATABASE_URL'), reason='Requires real PostgreSQL with migrations 001–005.')


@pytest.fixture
def centers():
    url = os.environ['DATABASE_URL']
    repo = StaffRepository(url)
    made = []
    try:
        data = {}
        for tag in ('A', 'B'):
            username = 'family.' + uuid4().hex
            _, center = repo.bootstrap_owner(tag + ' Owner', tag + '@example.test', username,
                                             generate_password_hash(PASSWORD), center_name=tag + ' Center')
            made.append(center)
            family = uuid4()
            with repo.connect() as conn:
                conn.execute("INSERT INTO families(id,center_id,parent_name,phone) VALUES(%s,%s,%s,'71123456')",
                             (family, center, 'Maya ' + tag))
                conn.execute("INSERT INTO students(center_id,family_id,first_name,last_name) VALUES(%s,%s,'Karim','Haddad')",
                             (center, family))
            data[tag] = dict(center=center, username=username, family=family)
        app = create_app({'TESTING': True, 'SECRET_KEY': 'test-cookie-key', 'AUTH_REPOSITORY': repo})
        yield app, url, data
    finally:
        with repo.connect() as conn:
            for center in made:
                for table in ('students', 'families', 'staff_sessions', 'staff_credentials', 'staff'):
                    conn.execute(f'DELETE FROM {table} WHERE center_id=%s', (center,))


def stored_language(url, family):
    with psycopg.connect(url) as conn:
        return conn.execute('SELECT preferred_language::text FROM families WHERE id=%s', (family,)).fetchone()[0]


def test_ac1_french_is_stored_in_postgres_and_shown(centers):
    app, url, data = centers
    client = app.test_client()
    signin(client, data['A']['username'])
    family = data['A']['family']
    edit = f'/families/{family}/edit'
    response = client.post(edit, data=dict(csrf=csrf(client, edit), parent_name='Maya A', phone='71123456',
                                           email='', preferred_language='fr'))
    assert response.status_code == 302
    assert stored_language(url, family) == 'fr'
    page = client.get(f'/families/{family}')
    assert 'Français'.encode() in page.data and b'Ready for notices' in page.data
    assert b'Karim Haddad' in page.data


def test_ac2_missing_language_is_null_and_flagged(centers):
    app, url, data = centers
    client = app.test_client()
    signin(client, data['A']['username'])
    family = data['A']['family']
    assert stored_language(url, family) is None
    assert b'Incomplete for notices' in client.get(f'/families/{family}').data
    listing = client.get('/families')
    assert b'Maya A' in listing.data and b'Maya B' not in listing.data


def test_other_center_cannot_read_or_change_the_family(centers):
    app, url, data = centers
    client = app.test_client()
    signin(client, data['A']['username'])
    foreign = data['B']['family']
    assert client.get(f'/families/{foreign}').status_code == 404
    edit = f'/families/{foreign}/edit'
    response = client.post(edit, data=dict(csrf=csrf(client, '/workspace'), parent_name='Changed',
                                           phone='71123456', email='', preferred_language='fr'))
    assert response.status_code == 404
    with psycopg.connect(url) as conn:
        row = conn.execute('SELECT parent_name,preferred_language FROM families WHERE id=%s', (foreign,)).fetchone()
    assert row == ('Maya B', None)


def test_repository_scopes_updates_by_center(centers):
    _, url, data = centers
    other_center = FamilyStore(url, data['B']['center'])
    values = dict(parent_name='Hijack', phone='71123456', email=None, preferred_language='ar')
    assert other_center.save_family_profile(data['A']['family'], values) is None
    assert stored_language(url, data['A']['family']) is None


def test_database_enum_still_rejects_unknown_languages(centers):
    _, url, data = centers
    repo = FamilyStore(url, data['A']['center'])
    with pytest.raises(psycopg.errors.InvalidTextRepresentation):
        repo.save_family_profile(data['A']['family'], dict(parent_name='Maya A', phone='71123456',
                                                           email=None, preferred_language='de'))
