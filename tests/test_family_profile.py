"""TD-13 acceptance: family profile with parent contact and preferred language.

AC1  Given a family, when Maya saves French as the preference, it is stored and
     shown on the family profile.
AC2  Given no language selected, the family profile is flagged incomplete for
     notices (EX-7.1, A4).
Plus TD-5 rules: another center's family is Not found and never changed.
"""
from copy import deepcopy
from uuid import uuid4
import pytest
from tutordesk_app import create_app
from tutordesk_app.family_profile import ProfileError, notice_problems, parse_profile_form
from test_auth import MemoryStaff, csrf, signin


class FakeFamilies:
    """In-memory stand-in for FamilyStore, with two centers' families."""
    def __init__(self, a, b):
        self.a, self.b = a, b
        self.families = []
        self.writes = []
        self.calls = []
        self.add_family(a, 'Maya Haddad', phone='71 123 456', email=None, language=None, children=('Karim',))
        self.add_family(a, 'Rami Khoury', phone=None, email='rami@example.test', language='ar')
        self.add_family(b, 'B-private Family', phone='03 999 999', email=None, language='en')

    def add_family(self, center, name, phone, email, language, children=()):
        family = dict(id=uuid4(), center_id=center, parent_name=name, phone=phone, email=email,
                      preferred_language=language,
                      children=[dict(id=uuid4(), first_name=child, last_name=name.split()[-1]) for child in children])
        self.families.append(family)
        return family

    def family(self, name):
        return next(f for f in self.families if f['parent_name'] == name)

    def factory(self, url, center):
        self.calls.append(center)
        state = self

        def mine():
            return [f for f in state.families if f['center_id'] == center]

        def public(f):
            return {k: deepcopy(v) for k, v in f.items() if k not in ('center_id', 'children')}

        class Bound:
            def families_overview(self):
                return [dict(public(f), children=len(f['children']))
                        for f in sorted(mine(), key=lambda f: f['parent_name'].lower())]

            def family_profile(self, identity):
                f = next((f for f in mine() if f['id'] == identity), None)
                return None if f is None else {'family': public(f), 'children': deepcopy(f['children'])}

            def save_family_profile(self, identity, values):
                for f in mine():
                    if f['id'] == identity:
                        f.update(values)
                        state.writes.append(('family', identity))
                        return public(f)
                return None
        return Bound()


@pytest.fixture
def setup():
    auth = MemoryStaff()
    data = FakeFamilies(auth.center, uuid4())
    app = create_app({'TESTING': True, 'AUTH_REPOSITORY': auth, 'FAMILY_STORE_FACTORY': data.factory})
    return app, auth, data


def form(client, page, **values):
    fields = dict(parent_name='Maya Haddad', phone='71 123 456', email='', preferred_language='fr')
    fields.update(values)
    fields['csrf'] = csrf(client, page)
    return fields


# ---------- AC1: French is stored and shown

def test_ac1_saving_french_stores_it_and_shows_it_on_the_profile(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    maya = data.family('Maya Haddad')
    edit = f'/families/{maya["id"]}/edit'
    response = client.post(edit, data=form(client, edit, preferred_language='fr'))
    assert response.status_code == 302 and response.headers['Location'].endswith(f'/families/{maya["id"]}?saved=1')
    assert data.family('Maya Haddad')['preferred_language'] == 'fr'
    profile = client.get(f'/families/{maya["id"]}?saved=1')
    assert profile.status_code == 200
    assert 'Français'.encode() in profile.data
    assert b'Family profile saved.' in profile.data
    assert b'Ready for notices' in profile.data and b'Incomplete for notices' not in profile.data


def test_profile_shows_parent_contact_language_and_children(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'attendance')
    page = client.get(f'/families/{data.family("Rami Khoury")["id"]}')
    assert page.status_code == 200
    assert b'Rami Khoury' in page.data and b'rami@example.test' in page.data
    assert 'العربية'.encode() in page.data
    assert b'No students are linked to this family.' in page.data
    maya = client.get(f'/families/{data.family("Maya Haddad")["id"]}')
    assert b'Karim Haddad' in maya.data and b'71 123 456' in maya.data


# ---------- AC2: no language means incomplete for notices

def test_ac2_no_language_flags_profile_incomplete_for_notices(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    page = client.get(f'/families/{data.family("Maya Haddad")["id"]}')
    assert b'Incomplete for notices' in page.data
    assert b'Choose a preferred language before notices can be reviewed or sent.' in page.data
    assert b'Not set' in page.data


def test_ac2_clearing_the_language_stores_null_and_flags_it(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    rami = data.family('Rami Khoury')
    edit = f'/families/{rami["id"]}/edit'
    response = client.post(edit, data=form(client, edit, parent_name='Rami Khoury', phone='',
                                           email='rami@example.test', preferred_language=''))
    assert response.status_code == 302
    assert data.family('Rami Khoury')['preferred_language'] is None
    assert b'Incomplete for notices' in client.get(f'/families/{rami["id"]}').data


def test_family_list_marks_each_family_and_counts_incomplete(setup):
    app, _, _ = setup
    client = app.test_client()
    signin(client, 'billing')
    page = client.get('/families')
    assert page.status_code == 200
    assert page.data.count(b'Incomplete for notices') == 1 and page.data.count(b'Ready for notices') == 1
    assert b'1 of 2 families are incomplete for notices.' in page.data
    assert b'B-private' not in page.data


def test_rules_never_choose_a_language_silently():
    assert notice_problems(dict(preferred_language=None, phone='71123456')) == ['family.reason.language']
    assert notice_problems(dict(preferred_language='fr', phone=None, email=None)) == ['family.reason.contact']
    assert notice_problems(dict(preferred_language='fr', phone=None, email='a@b.co')) == []
    assert parse_profile_form(dict(parent_name='A', phone='71123456', preferred_language=''))['preferred_language'] is None


# ---------- Validation

@pytest.mark.parametrize('values,message', [
    (dict(parent_name='  '), b'Parent name is required'),
    (dict(phone='', email=''), b'Enter a phone number or an email.'),
    (dict(phone='call me'), b'Phone may contain digits'),
    (dict(phone='12'), b'Phone may contain digits'),
    (dict(email='not-an-email'), b'Enter a valid email address'),
    (dict(preferred_language='de'), b'Choose Arabic, French, English or Not set.'),
])
def test_invalid_input_is_rejected_without_saving(setup, values, message):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    maya = data.family('Maya Haddad')
    edit = f'/families/{maya["id"]}/edit'
    before = deepcopy(maya)
    response = client.post(edit, data=form(client, edit, **values))
    assert response.status_code == 422 and message in response.data
    assert data.family('Maya Haddad') == before and not data.writes


def test_parse_trims_and_stores_blank_contact_as_null():
    values = parse_profile_form(dict(parent_name='  Maya  ', phone=' 71 123 456 ', email='  ', preferred_language='ar'))
    assert values == dict(parent_name='Maya', phone='71 123 456', email=None, preferred_language='ar')
    with pytest.raises(ProfileError):
        parse_profile_form(dict(parent_name='x' * 201, phone='71123456', preferred_language='en'))


def test_errors_are_shown_in_the_interface_language(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    client.get('/workspace?lang=ar')
    edit = f'/families/{data.family("Maya Haddad")["id"]}/edit'
    response = client.post(edit, data=form(client, edit, phone='', email=''))
    assert response.status_code == 422
    assert 'أدخل رقم هاتف أو بريداً إلكترونياً.'.encode() in response.data


# ---------- Roles, CSRF and center isolation (TD-4/TD-5 rules)

def test_billing_staff_can_view_but_not_edit(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'billing')
    maya = data.family('Maya Haddad')
    page = client.get(f'/families/{maya["id"]}')
    assert page.status_code == 200 and b'Edit profile' not in page.data
    assert client.get(f'/families/{maya["id"]}/edit').status_code == 403


def test_attendance_staff_can_edit(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'attendance')
    maya = data.family('Maya Haddad')
    edit = f'/families/{maya["id"]}/edit'
    assert client.post(edit, data=form(client, edit, preferred_language='en')).status_code == 302
    assert data.family('Maya Haddad')['preferred_language'] == 'en'


def test_edit_requires_csrf(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    maya = data.family('Maya Haddad')
    fields = form(client, f'/families/{maya["id"]}/edit')
    fields.pop('csrf')
    assert client.post(f'/families/{maya["id"]}/edit', data=fields).status_code == 403
    assert not data.writes


def test_other_centers_family_is_not_found_and_unchanged(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    foreign = data.family('B-private Family')
    before = deepcopy(foreign)
    assert client.get(f'/families/{foreign["id"]}').status_code == 404
    edit = f'/families/{foreign["id"]}/edit'
    assert client.get(edit).status_code == 404
    response = client.post(edit, data=form(client, '/workspace', parent_name='Changed', preferred_language='fr'))
    assert response.status_code == 404
    assert data.family('B-private Family') == before and not data.writes


def test_browser_center_claim_is_rejected(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    assert client.get('/families?center_id=' + str(data.b)).status_code == 400
    client.get('/families')
    assert data.calls and all(center == data.a for center in data.calls)


def test_signed_out_visitor_is_sent_to_sign_in(setup):
    app, _, _ = setup
    response = app.test_client().get('/families')
    assert response.status_code == 302 and '/login' in response.headers['Location']
