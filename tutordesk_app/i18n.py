"""TD-12: Arabic/French/English interface text and right-to-left layout.

Every visible string lives in translations/<code>.py under the same key.
Templates call t(<key>) or t(<key>, name=value); Python code calls translate().
check_catalogs() is the rule enforced in CI (tests/test_translations.py):
a key added to one language file must be added to all three.

Choosing a language: any page link with ?lang=ar, ?lang=fr or ?lang=en.
The choice is kept in its own cookie, so it survives TD-4's sign-in (which
clears the session). This adds no new URL route.
"""
import re
import string
from pathlib import Path
from urllib.parse import urlencode
from flask import g, request
from .translations import CATALOGS

LANGUAGES = ('en', 'fr', 'ar')          # same codes as the TD-3 language_code enum
DEFAULT_LANGUAGE = 'en'
RTL_LANGUAGES = frozenset({'ar'})
COOKIE = 'tutordesk_lang'               # interface choice only; never a security decision
PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / 'templates'
# Literal keys passed to t(...) in templates or translate(...) in Python, e.g. nav.families.
# Complete keys only: dynamic prefixes built as 'language.' ~ code are tested separately.
KEY_USE = re.compile(r"""\b(?:t|translate)\(\s*['"]([a-z0-9_]+(?:\.[a-z0-9_]+)+)['"]""")


def catalog(language):
    return CATALOGS[language]


def current_language():
    language = getattr(g, 'language', None)
    if language in LANGUAGES:
        return language
    chosen = request.cookies.get(COOKIE, '')
    return chosen if chosen in LANGUAGES else DEFAULT_LANGUAGE


def text_direction(language=None):
    return 'rtl' if (language or current_language()) in RTL_LANGUAGES else 'ltr'


def translate(key, language=None, **values):
    language = language if language in LANGUAGES else current_language()
    text = catalog(language).get(key)
    if text is None:
        # CI rejects missing keys; at runtime show English rather than breaking a page.
        text = catalog(DEFAULT_LANGUAGE).get(key, key)
    return text.format(**values) if values else text


def language_url(language):
    """The current page in another language, keeping its other query values."""
    values = {k: v for k, v in request.args.items(multi=True) if k != 'lang'}
    return request.path + '?' + urlencode(list(values.items()) + [('lang', language)])


def placeholders(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def used_keys():
    """Every literal key referenced by templates and Python modules in this package."""
    found = {}
    sources = list(TEMPLATE_DIR.glob('*.html')) + list(PACKAGE_DIR.glob('*.py'))
    for path in sources:
        for key in KEY_USE.findall(path.read_text(encoding='utf-8')):
            found.setdefault(key, set()).add(path.name)
    return found


def check_catalogs():
    """Return a list of problems; an empty list means all three files are complete."""
    problems = []
    catalogs = {code: catalog(code) for code in LANGUAGES}
    all_keys = set().union(*catalogs.values())
    for code, data in catalogs.items():
        for key in sorted(all_keys - set(data)):
            problems.append(f'{code}.py is missing "{key}"')
        for key, text in sorted(data.items()):
            if not isinstance(text, str) or not text.strip():
                problems.append(f'{code}.py has an empty value for "{key}"')
    for key in sorted(all_keys):
        expected = placeholders(catalogs['en'].get(key, '') or '')
        for code in LANGUAGES:
            text = catalogs[code].get(key)
            if isinstance(text, str) and placeholders(text) != expected:
                problems.append(f'{code}.py "{key}" must use the placeholders {sorted(expected)}')
    for key, files in sorted(used_keys().items()):
        if key not in all_keys:
            problems.append(f'"{key}" is used in {", ".join(sorted(files))} but is in no translation file')
    return problems


def pick_language_from_link():
    chosen = request.args.get('lang')
    if chosen in LANGUAGES:
        g.language = chosen


def remember_language(response):
    chosen = getattr(g, 'language', None)
    if chosen in LANGUAGES and request.cookies.get(COOKIE) != chosen:
        response.set_cookie(COOKIE, chosen, max_age=60 * 60 * 24 * 365, httponly=True, samesite='Lax',
                            secure=request.is_secure)
    return response


def init_i18n(app):
    app.before_request(pick_language_from_link)
    app.after_request(remember_language)
    app.jinja_env.globals.update(
        t=translate,
        current_language=current_language,
        text_direction=text_direction,
        language_url=language_url,
        interface_languages=LANGUAGES,
    )
