"""TD-12 acceptance: AR/FR/EN files stay complete, and Arabic pages are right-to-left.

This file is the CI check for "adding a new string requires an entry in all three
language files": GitHub Actions already runs `pytest tests`, so a missing key fails
the build. Run it alone with:  python -m pytest tests/test_translations.py -q

The right-to-left screen tests need the few lines from TD12_13_FOR_RALPH.md in
auth_base.html and __init__.py; until those are added they fail on purpose.
"""
import re
from uuid import uuid4
import pytest
from tutordesk_app import create_app, i18n
from test_auth import MemoryStaff, signin
from test_center_scope import FakeCenters
from test_family_profile import FakeFamilies

NOT_INTEGRATED = 'auth_base.html does not set lang/dir yet: apply TD12_13_FOR_RALPH.md'


def test_all_three_language_files_have_the_same_complete_keys():
    problems = i18n.check_catalogs()
    assert problems == [], 'Translation files are incomplete:\n' + '\n'.join(problems)


def test_every_key_used_in_templates_and_code_exists():
    used = i18n.used_keys()
    assert used, 'No t(...) calls found; the scanner pattern no longer matches the templates.'
    assert {key for key in used if key not in i18n.catalog('en')} == set()


def test_language_name_keys_exist_for_the_language_links():
    # Built as 'language.' ~ code in templates, so the literal-key scan cannot see them.
    for code in i18n.LANGUAGES:
        for language in i18n.LANGUAGES:
            assert ('language.' + language) in i18n.catalog(code)


def test_check_reports_a_key_missing_from_one_language(monkeypatch):
    original = i18n.catalog

    def without_french_key(code):
        data = dict(original(code))
        if code == 'fr':
            data.pop('nav.families')
        return data

    monkeypatch.setattr(i18n, 'catalog', without_french_key)
    assert 'fr.py is missing "nav.families"' in i18n.check_catalogs()


def test_check_reports_mismatched_placeholders(monkeypatch):
    original = i18n.catalog

    def broken(code):
        data = dict(original(code))
        if code == 'ar':
            data['families.incomplete_count'] = 'غير مكتمل'
        return data

    monkeypatch.setattr(i18n, 'catalog', broken)
    assert any('ar.py "families.incomplete_count"' in p for p in i18n.check_catalogs())


def test_check_reports_an_empty_value(monkeypatch):
    original = i18n.catalog
    monkeypatch.setattr(i18n, 'catalog', lambda code: dict(original(code), **({'family.save': ' '} if code == 'en' else {})))
    assert 'en.py has an empty value for "family.save"' in i18n.check_catalogs()


@pytest.fixture
def app():
    auth = MemoryStaff()
    other = uuid4()
    centers = FakeCenters(auth.center, other)
    families = FakeFamilies(auth.center, other)
    return create_app({'TESTING': True, 'AUTH_REPOSITORY': auth, 'CENTER_REPOSITORY_FACTORY': centers.factory,
                       'FAMILY_STORE_FACTORY': families.factory})


def html_tag(page):
    return re.search(rb'<html[^>]*>', page.data).group(0)


def test_default_is_english_left_to_right(app):
    page = app.test_client().get('/login')
    assert b'lang="en"' in html_tag(page) and b'dir="ltr"' in html_tag(page), NOT_INTEGRATED


def test_language_link_switches_and_is_remembered(app):
    client = app.test_client()
    first = client.get('/login?lang=ar')
    assert b'dir="rtl"' in html_tag(first), NOT_INTEGRATED
    assert i18n.COOKIE + '=ar' in first.headers.get('Set-Cookie', '')
    assert b'dir="rtl"' in html_tag(client.get('/login'))       # no ?lang needed afterwards


@pytest.mark.parametrize('path', ['/workspace', '/families', '/classes', '/billing', '/enrollment', '/staff',
                                  '/families/' + str(uuid4())])
def test_every_signed_in_screen_is_rtl_in_arabic(app, path):
    client = app.test_client()
    signin(client, 'owner')
    client.get('/workspace?lang=ar')
    page = client.get(path)
    assert page.status_code in (200, 404)
    tag = html_tag(page)
    assert b'lang="ar"' in tag and b'dir="rtl"' in tag, f'{path}: {NOT_INTEGRATED}'


def test_language_choice_survives_sign_in(app):
    # TD-4 clears the session at sign-in; the language lives in its own cookie.
    client = app.test_client()
    client.get('/login?lang=ar')
    signin(client, 'owner')
    assert b'dir="rtl"' in html_tag(client.get('/workspace')), NOT_INTEGRATED


def test_french_and_arabic_text_on_the_families_page(app):
    client = app.test_client()
    signin(client, 'owner')
    assert 'العائلات'.encode() in client.get('/families?lang=ar').data
    page = client.get('/families?lang=fr')
    assert 'Familles'.encode() in page.data and b'dir="ltr"' in html_tag(page)


def test_unknown_language_is_ignored(app):
    client = app.test_client()
    page = client.get('/login?lang=de')
    assert 'Set-Cookie' not in page.headers or i18n.COOKIE not in page.headers['Set-Cookie']
    client.set_cookie(i18n.COOKIE, 'xx')
    assert b'dir="ltr"' in html_tag(client.get('/login'))


def test_language_links_keep_the_page_and_its_other_values(app):
    with app.test_request_context('/families?saved=1&lang=fr'):
        assert i18n.language_url('ar') == '/families?saved=1&lang=ar'


def test_family_pages_use_direction_neutral_styles():
    styles = (i18n.TEMPLATE_DIR / '_family_styles.html').read_text(encoding='utf-8')
    assert 'left' not in styles and 'right' not in styles
    assert 'text-align:start' in styles


# ---- TD-21/28/29/39: Sandro's billing_*.py files sit beside the shared language files.

def test_billing_files_never_repeat_a_shared_key():
    from tutordesk_app.translations import PARTS
    for code, (shared, billing) in PARTS.items():
        assert set(shared) & set(billing) == set(), f'{code}: key defined in both files'


def test_no_text_uses_the_reserved_language_placeholder():
    # translate(key, language=...) chooses the language, so {language} could never be filled.
    for code in i18n.LANGUAGES:
        assert [k for k, v in i18n.catalog(code).items() if '{language}' in v] == []


def test_dynamic_billing_keys_exist():
    # Built with ~ in templates, so the literal-key scan cannot see them.
    needed = [f'channel.{c}' for c in ('cash', 'whish', 'omt')] + \
             [f'notice.kind.{k}' for k in ('fee', 'lesson')] + \
             [f'notice.status.{s}' for s in ('draft', 'sent')] + \
             [f'language_name.{c}' for c in i18n.LANGUAGES] + \
             [f'day.{d}' for d in ('sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday')]
    for code in i18n.LANGUAGES:
        assert [key for key in needed if key not in i18n.catalog(code)] == [], code
