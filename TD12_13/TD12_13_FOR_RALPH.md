# For Ralph: connect TD-12 and TD-13 to the app

Sandro's TD-12/TD-13 package adds **only new files** and does not change anyone else's files.
Two of your files need a few lines so the app turns the new code on. You make these changes in your own files:
**7 small edits** (2 in `__init__.py`, 5 in `auth_base.html`). Each one is "find this, replace with that".

## 1. `tutordesk_app/__init__.py`

Turn on translations (TD-12). Add 2 lines right after `init_auth(app)`:

Find:

```
    init_auth(app)
```

Replace with:

```
    init_auth(app)
    from .i18n import init_i18n
    init_i18n(app)
```

## 2. `tutordesk_app/__init__.py`

Register the Families pages (TD-13). Add 1 line right before `init_center_routes(app)`:

Find:

```
    init_center_routes(app)
```

Replace with:

```
    from . import family_routes  # noqa: F401  TD-13 pages join the center blueprint
    init_center_routes(app)
```

## 3. `tutordesk_app/templates/auth_base.html`

Set the page language and direction (TD-12). Replace the start of line 1:

Find:

```
<!doctype html><html lang="en"><head>
```

Replace with:

```
{%- set lang = current_language() -%}<!doctype html><html lang="{{ lang }}" dir="{{ text_direction(lang) }}"><head>
```

## 4. `tutordesk_app/templates/auth_base.html`

Let the header wrap on small screens (no clipped text):

Find:

```
header{display:flex;
```

Replace with:

```
header{display:flex;flex-wrap:wrap;
```

## 5. `tutordesk_app/templates/auth_base.html`

Align table text to the start of the line, so it is on the right in Arabic:

Find:

```
th,td{text-align:left;
```

Replace with:

```
th,td{text-align:start;
```

## 6. `tutordesk_app/templates/auth_base.html`

Add the language links after the TutorDesk name:

Find:

```
<strong class="brand">TutorDesk</strong>
```

Replace with:

```
<strong class="brand">TutorDesk</strong>
<span>{% for code in interface_languages %}<a href="{{ language_url(code) }}" lang="{{ code }}" dir="{{ text_direction(code) }}"{% if code == lang %} aria-current="true"{% endif %}>{{ t('language.' ~ code) }}</a> {% endfor %}</span>
```

## 7. `tutordesk_app/templates/auth_base.html`

Add the Families link to the menu, after Classes:

Find:

```
 · <a href="{{ url_for('center.classes') }}">Classes</a>
```

Replace with:

```
 · <a href="{{ url_for('center.classes') }}">Classes</a>
 · <a href="{{ url_for('center.families') }}">{{ t('nav.families') }}</a>
```

## After the edits

- Run `python -m pytest tests -q`. The TD-12 right-to-left tests in `tests/test_translations.py` fail until these edits are in, and pass afterwards.
- Nothing else changes: no migration, no new dependency, no new public URL (the language links use `?lang=ar` on the current page), so your TD-5 endpoint test passes unchanged.
- Optional: the other menu labels can use `t('nav.workspace')`, `t('nav.classes')` and so on; the Arabic and French text is already in the translation files.
- `home.html` does not use `auth_base.html`. To flip it too, give its `<html>` tag the same `lang`/`dir` as edit 3.
