"""TD-6 and TD-7 screens with an in-memory store (no database needed).

TD-6  Create class with schedule and capacity validation (FR-2, UC-2, EX-2.1, EX-2.3)
TD-7  Baccalaureate track and exam-period templates (FR-2, F3)
Real database behaviour is in tests/test_class_postgres.py.
"""
from datetime import date, time
from uuid import UUID, uuid4
import pytest
from tutordesk_app import create_app, i18n
from tutordesk_app.class_routes import ERROR_KEYS
from tutordesk_app.class_store import ClassFormError, parse_class_errors
from tutordesk_app.class_templates import DAY_KEYS, EXAM_LABEL_KEYS, EXAM_PERIODS, TRACK_LABEL_KEYS, TRACKS
from test_auth import MemoryStaff, csrf, signin


class FakeClasses:
    """Stand-in for ClassStore. Mirrors create_class()'s capacity/schedule rules closely enough
    to drive the screens; the real rules are tested against PostgreSQL."""
    def __init__(self, a, b):
        self.a, self.b = a, b
        self.classes = []
        self.saved_calls = []
        self.add(b, 'B-private class')

    def add(self, center, name, **extra):
        row = dict(id=uuid4(), center_id=center, name=name, subject='Math', level='Grade 12',
                   bac_track=None, exam_period=None, max_enrollment=20, weekday=1,
                   start_time=time(16), end_time=time(18), start_date=date(2026, 11, 16),
                   end_date=None, sessions=16, submission_id=None)
        row.update(extra)
        self.classes.append(row)
        return row

    @staticmethod
    def check(form):
        errors = {}
        if not form.get('name'):
            errors['name'] = 'required'
        cap = form.get('max_enrollment', '')
        if not cap:
            errors['max_enrollment'] = 'required'
        elif not cap.lstrip('-').isdigit():
            errors['max_enrollment'] = 'not_an_integer'
        elif int(cap) <= 0:
            errors['max_enrollment'] = 'must_be_positive'
        for field in ('weekday', 'start_time', 'end_time', 'start_date'):
            if not form.get(field):
                errors[field] = 'required'
        return errors

    def factory(self, url, center):
        state = self

        def mine():
            return [c for c in state.classes if c['center_id'] == center]

        def public(row):
            return {k: v for k, v in row.items() if k not in ('center_id', 'submission_id')}

        class Bound:
            def list_classes(self):
                return [public(c) for c in mine()]

            def get_class(self, identity):
                row = next((c for c in mine() if c['id'] == identity), None)
                return None if row is None else public(row)

            def create_class(self, submission_id, form):
                state.saved_calls.append((submission_id, dict(form)))
                existing = next((c for c in mine() if c['submission_id'] == submission_id), None)
                if existing:
                    return public(existing), False
                errors = state.check(form)
                if errors:
                    raise ClassFormError(errors)
                row = state.add(center, form['name'], subject=form['subject'], level=form['level'],
                                bac_track=form['bac_track'] or None, exam_period=form['exam_period'] or None,
                                max_enrollment=int(form['max_enrollment']), weekday=int(form['weekday']),
                                start_time=time.fromisoformat(form['start_time']),
                                end_time=time.fromisoformat(form['end_time']),
                                start_date=date.fromisoformat(form['start_date']), submission_id=submission_id)
                return public(row), True
        return Bound()


@pytest.fixture
def setup():
    auth = MemoryStaff()
    data = FakeClasses(auth.center, uuid4())
    app = create_app({'TESTING': True, 'AUTH_REPOSITORY': auth, 'CLASS_STORE_FACTORY': data.factory})
    return app, auth, data


def good(**changes):
    values = dict(name='Bac Life Sciences - Biology', subject='Biology', level='Grade 12',
                  bac_track='life_sciences', exam_period='first_session', max_enrollment='20',
                  weekday='1', start_time='16:00', end_time='18:00', start_date='2026-11-16', end_date='')
    values.update(changes)
    return values


def post(client, **changes):
    page = client.get('/classes/new')
    submission = page.data.split(b'name="submission_id" value="')[1].split(b'"')[0].decode()
    return client.post('/classes/new', data=dict(good(**changes), csrf=csrf(client, '/classes/new'),
                                                 submission_id=submission)), submission


# ---------- TD-6 AC1: valid class saves and shows its values

def test_td6_ac1_capacity_20_with_schedule_saves_and_shows_values(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    response, _ = post(client)
    assert response.status_code == 302 and '?saved=1' in response.headers['Location']
    page = client.get(response.headers['Location'])
    assert page.status_code == 200
    for text in (b'Class saved.', b'Bac Life Sciences - Biology', b'Life Sciences', b'Monday',
                 b'16:00', b'18:00', b'2026-11-16', b'Official exams, first session'):
        assert text in page.data
    assert b'<dd>20</dd>' in page.data


# ---------- TD-6 AC2: invalid capacity or missing schedule is rejected, field named (TC-2.2)

@pytest.mark.parametrize('capacity,code', [('0', 'must_be_positive'), ('-1', 'must_be_positive'),
                                           ('2.5', 'not_an_integer'), ('', 'required')])
def test_td6_ac2_bad_capacity_is_rejected_and_named(setup, capacity, code):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    before = len(data.classes)
    response, _ = post(client, max_enrollment=capacity)
    assert response.status_code == 422 and len(data.classes) == before
    html = response.data.decode()
    assert 'id="max_enrollment_error"' in html and 'aria-invalid="true"' in html
    assert i18n.translate(ERROR_KEYS[code], 'en') in html
    assert f'value="{capacity}"' in html          # the typed value is kept for correction


def test_td6_ac2_missing_schedule_is_rejected_and_named(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    before = len(data.classes)
    response, _ = post(client, weekday='', start_time='')
    assert response.status_code == 422 and len(data.classes) == before
    assert b'id="weekday_error"' in response.data and b'id="start_time_error"' in response.data
    assert b'The class was not saved.' in response.data


def test_td6_retry_after_error_keeps_the_same_submission_id(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    response, submission = post(client, max_enrollment='0')
    assert f'name="submission_id" value="{submission}"'.encode() in response.data


def test_td6_resubmitting_the_same_form_does_not_duplicate(setup):
    """EX-2.3: the reply was lost and Maya presses Save again."""
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    first, submission = post(client)
    token = csrf(client, '/classes/new')
    again = client.post('/classes/new', data=dict(good(), csrf=token, submission_id=submission))
    assert again.status_code == 302 and '?saved=again' in again.headers['Location']
    assert first.headers['Location'].split('?')[0] == again.headers['Location'].split('?')[0]
    assert sum(c['name'] == 'Bac Life Sciences - Biology' for c in data.classes) == 1
    assert b'Nothing was duplicated.' in client.get(again.headers['Location']).data


def test_td6_only_the_manager_can_create_classes(setup):
    app, _, data = setup
    for role in ('attendance', 'billing'):
        client = app.test_client()
        signin(client, role)
        assert client.get('/classes/new').status_code == 403
        assert client.get('/classes/manage').status_code == 200
        assert b'Create class' not in client.get('/classes/manage').data


def test_td6_csrf_is_required(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    assert client.post('/classes/new', data=dict(good(), submission_id=str(uuid4()))).status_code in (400, 403)
    assert data.saved_calls == []


def test_td6_other_center_class_is_not_found_and_not_listed(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    hidden = next(c for c in data.classes if c['center_id'] == data.b)
    assert client.get(f'/classes/{hidden["id"]}/details').status_code == 404
    assert b'B-private class' not in client.get('/classes/manage').data


def test_td6_browser_cannot_choose_the_center(setup):
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    response = client.post('/classes/new', data=dict(good(), csrf=csrf(client, '/classes/new'),
                                                     submission_id=str(uuid4()), center_id=str(data.b)))
    assert response.status_code == 400 and data.saved_calls == []


# ---------- TD-7: the four Bac track templates and exam periods

def test_td7_new_class_page_offers_all_four_track_templates(setup):
    app, _, _ = setup
    client = app.test_client()
    signin(client, 'owner')
    page = client.get('/classes/new').data
    for name in (b'General Sciences', b'Life Sciences', b'Sociology and Economics', b'Literature and Humanities'):
        assert name in page
    for track in TRACKS:
        assert f'/classes/new?template={track}'.encode() in page


@pytest.mark.parametrize('track', TRACKS)
def test_td7_ac_each_template_prefills_then_saves_with_its_values(setup, track):
    """TC-2.1: from each of the four tracks, create a class with an exam period, schedule and
    capacity 20; the class retains those values."""
    app, _, data = setup
    client = app.test_client()
    signin(client, 'owner')
    page = client.get(f'/classes/new?template={track}').data.decode()
    assert f'<option value="{track}" selected>' in page
    assert '<option value="first_session" selected>' in page
    assert 'value="Grade 12"' in page
    name = page.split('id="name" name="name" value="')[1].split('"')[0]
    assert name.startswith('Bac ')
    submission = page.split('name="submission_id" value="')[1].split('"')[0]
    response = client.post('/classes/new', data=dict(good(name=name, bac_track=track, exam_period='second_session'),
                                                     template=track, csrf=csrf(client, '/classes/new'),
                                                     submission_id=submission))
    assert response.status_code == 302
    saved = next(c for c in data.classes if c['submission_id'] == UUID(submission))
    assert (saved['bac_track'], saved['exam_period'], saved['max_enrollment'], saved['weekday']) == \
           (track, 'second_session', 20, 1)


def test_td7_unknown_template_gives_a_blank_form(setup):
    app, _, _ = setup
    client = app.test_client()
    signin(client, 'owner')
    page = client.get('/classes/new?template=astrology').data
    assert b'id="name" name="name" value=""' in page
    assert b'<option value="" selected>Not a Bac class</option>' in page


def test_td7_template_labels_follow_the_interface_language(setup):
    app, _, _ = setup
    client = app.test_client()
    signin(client, 'owner')
    arabic = client.get('/classes/new?template=general_sciences&lang=ar').data.decode()
    assert 'dir="rtl"' in arabic and 'العلوم العامة' in arabic and 'بكالوريا العلوم العامة' in arabic
    french = client.get('/classes/new?lang=fr').data.decode()
    assert 'Sciences de la vie' in french and 'Examens officiels, première session' in french


# ---------- shared checks

def test_classes_page_links_to_class_management(setup):
    app, _, _ = setup
    client = app.test_client()
    signin(client, 'owner')
    listing = client.get('/classes/manage')
    assert listing.status_code == 200 and b'href="/classes/new"' in listing.data


def test_every_class_message_and_label_exists_in_all_three_languages():
    keys = set(ERROR_KEYS.values()) | set(TRACK_LABEL_KEYS.values()) | set(EXAM_LABEL_KEYS.values()) | set(DAY_KEYS)
    assert set(TRACK_LABEL_KEYS) == set(TRACKS) and set(EXAM_LABEL_KEYS) == set(EXAM_PERIODS)
    for code in i18n.LANGUAGES:
        missing = keys - set(i18n.catalog(code))
        assert not missing, f'{code}.py is missing {sorted(missing)}'


def test_database_field_errors_are_parsed():
    detail = '[{"field":"max_enrollment","code":"not_an_integer","message":"x"},' \
             '{"field":"weekday","code":"required","message":"y"},{"field":"max_enrollment","code":"other"}]'
    assert parse_class_errors(detail) == {'max_enrollment': 'not_an_integer', 'weekday': 'required'}
    assert parse_class_errors('not json') == {'form': 'invalid'}
