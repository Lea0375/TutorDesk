# Sandro — TD-12 and TD-13 handoff

**TD-12** Translation setup (AR/FR/EN) and right-to-left base layout · **TD-13** Family profile with parent contact and preferred language.

This package contains **only new files**. It does not replace or edit anyone else's files. No database migration and no new Python dependency: the `families` table from TD-3 already has `parent_name`, `phone`, `email` and a nullable `preferred_language` (`ar`/`fr`/`en`).

To switch the features on, Ralph adds 7 small lines to his own `__init__.py` and `auth_base.html`. They are written out exactly in **`TD12_13_FOR_RALPH.md`**.

## New files (all Sandro's)

| File | What it is |
| --- | --- |
| `tutordesk_app/i18n.py` | `t()` for templates, `?lang=ar/fr/en` language links remembered in a cookie, lang/dir helpers, the completeness check |
| `tutordesk_app/translations/en.py`, `fr.py`, `ar.py`, `__init__.py` | The interface text in the three languages (Python files, so the package build includes them) |
| `tutordesk_app/family_profile.py` | Validation and the "incomplete for notices" rule (no Flask/DB; reusable in TD-29 notices) |
| `tutordesk_app/family_store.py` | The family database queries, always limited to the signed-in center |
| `tutordesk_app/family_routes.py` | Pages: `/families`, `/families/<id>`, `/families/<id>/edit` |
| `tutordesk_app/templates/families.html`, `family_profile.html`, `family_edit.html`, `_family_styles.html` | The three screens and their own styles |
| `tests/test_translations.py`, `tests/test_family_profile.py`, `tests/test_family_postgres.py` | Tests |

## Acceptance criteria

| Story | Criterion | How it is met |
| --- | --- | --- |
| TD-12 | Arabic → every screen right-to-left, no clipped text | After Ralph's edits, the shared layout sets `<html lang dir>` from the chosen language for every screen. Tested on every signed-in screen, and checked in Chrome at desktop and phone width. |
| TD-12 | New string needs an entry in all three files (CI) | `tests/test_translations.py` fails if a key is missing from a language, empty, has different `{placeholders}`, or is used in a template but defined nowhere. CI already runs `pytest tests`. |
| TD-13 | Maya saves French → stored and shown | Edit form saves to PostgreSQL; profile shows *Français*. Tested in memory and on real PostgreSQL. |
| TD-13 | No language → flagged incomplete for notices | "Not set" is stored as NULL, never guessed (A4). Profile and list show *Incomplete for notices* with the reason. |

Also checked: another center's family returns Not found and is never changed; edits need the CSRF token; Billing staff can view but not edit.

## Validation performed

- With the new files added and **no** other changes: the team's existing 74 tests still pass, and no file name collides with an existing file.
- With Ralph's 7 edits applied: **119 tests pass** on real PostgreSQL 16 with migrations 001–007 (74 existing + 45 new).
- Chrome, Arabic, 1280 px and 390 px: Workspace, Families, Profile, Edit, Classes and Billing are all `dir="rtl"` with no clipped text and no sideways scroll. French and English are `dir="ltr"`. Saving French in the browser stored `fr` in the database.

## To confirm with the team

- **Who may edit family profiles:** Owner/Manager and Attendance staff (the roles that enroll families); Billing staff can view. Ralph confirms in TD-22.
- **Arabic and French wording:** a native speaker should read it before the demo.
- **Not yet translated:** the menu labels and the existing billing, classes, enrollment, staff and sign-in screens. They already display right-to-left; their owners can move text into the language files with `t('…')`.
- **Noticed, outside these stories:** `scripts/db_migrate.py` looks for SQL in `Documents/tutordesk/db/…`, but the repository keeps it in `db/`.
