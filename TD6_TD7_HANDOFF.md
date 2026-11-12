# Michael: TD-6, TD-7 and the combined app

**TD-6** Create class with schedule and capacity validation · **TD-7** Baccalaureate track and exam-period templates.

## 1. The app is now combined at the repository root

Until now each card lived in its own folder (TD1, TD4, TD5, TD12_13). Their handoff notes said to extract them **at the repository root**, in order, so that they form one app. This upload does exactly that:

TD-1 → TD-4 → TD-5 → TD-12/13 → Ralph's 7 edits from `TD12_13_FOR_RALPH.md` → TD-6/TD-7.

Nothing in the card folders, `db/`, `td8/`, `td9/` or `td10/` was changed or deleted. The folders stay as the record of each person's work.

Two path fixes (the bug Sandro reported): `scripts/db_migrate.py` and `scripts/run_checks.py` looked in `Documents/tutordesk/…`; they now use `db/…` and the repository root.

## 2. TD-6 and TD-7

| File | What it is |
| --- | --- |
| `tutordesk_app/class_templates.py` | TD-7: the 4 Bac tracks (same codes as the TD-3 enum) and the exam periods |
| `tutordesk_app/class_store.py` | Calls the existing `create_class()` SQL (migration 007) and creates the weekly sessions in the same transaction |
| `tutordesk_app/class_routes.py` | Pages `/classes/manage`, `/classes/new`, `/classes/<id>/details` on the TD-5 center blueprint |
| `templates/class_list.html`, `class_form.html`, `class_detail.html`, `_class_styles.html` | The screens |
| `translations/en.py`, `fr.py`, `ar.py` | 58 new lines in each language |
| `tests/test_class_setup.py`, `tests/test_class_postgres.py` | 37 tests |

Small edits to others' files: one import line in `__init__.py`; on Ralph's Classes page a link, the live updater (below) and one endpoint; on Ralph's enrollment route a clearer full-class message.

| Card | Criterion | How it is met |
| --- | --- | --- |
| TD-6 | Capacity 20 with a schedule → saves and shows its values | Detail page shows every saved value; tested on PostgreSQL |
| TD-6 | Capacity 0, -1, 2.5 or no schedule → rejected, field named (TC-2.2) | Red message under the exact field, nothing saved, typed value kept |
| TD-6 | Lost reply / double Save (EX-2.3) | Same submission id → existing class returned, no duplicate |
| TD-7 | Each of the 4 tracks with an exam period, schedule and capacity 20 keeps those values; with 18 booked, availability is 2 (TC-2.1) | One PostgreSQL test per track |

Also: only Owner/Manager can create classes (UC-2 precondition); attendance and billing staff can view. Another center's class is Not found. Classes get weekly sessions (16 if no last week), so they appear on Classes and Enrollment.

## 2b. Demo features the team asked for

| Feature | What changed | Tests |
| --- | --- | --- |
| Live places across devices (FR-3, NF-7) | `GET /classes/live-places` (signed-in, same center-bound query as the Classes page) + a small script on `center_classes.html` that refreshes the Places column every 3 s and highlights changes. No new tables. | `tests/test_live_places.py` |
| Last-seat race message (FR-4, TC-1.3) | `/enrollment` now says "This class is full. Another enrollment took the last place." when TD-9's check or TD-10's lock rejects a booking (was a generic message). The race protection itself is TD-10's, unchanged. | Two simultaneous requests: exactly one succeeds, the other sees the message |

Step-by-step demo: `DEMO_SCRIPT.md`.

## 2c. Shared look (UI polish)

Looks only: no database, logic, permission or deployment change.

- `templates/auth_base.html`: new top bar (logo, menu with the current page highlighted, EN/FR/AR switch, name and role, Sign out) and shared styles for cards, tables, forms and buttons. The menu now uses Sandro's translation keys, so it is translated in French and Arabic. Ralph's 7 TD-12 edits are kept (lang/dir, language links, Families link).
- `templates/workspace.html`: shortcut cards depending on the role.
- `templates/center_classes.html`: one card per class with the next 4 sessions, colored place badges (green, orange at 3 or fewer, red when full), a seats bar and "Show all". Live updates kept. `center_routes.classes()` now also passes the current time (to show upcoming sessions first).
- 22 new interface lines in each language file.
- Checked: 162 tests pass; every page opened as Owner, Attendance and Billing staff, in English and Arabic, desktop and phone width; the live update seen in a browser.

## 3. Results

- **162 tests pass** on PostgreSQL 16 with migrations 001-007 (119 existing + 43 new). `scripts/run_checks.py`: all checks pass, including TD-3/4/9/10 SQL and the TD-8/9/10 suites.
- Checked in Chrome: English desktop, Arabic phone width (right-to-left), and a laptop window updating from 20 to 19 places by itself while a second browser enrolled a student.

## 4. Deployment files

- `Dockerfile` now also copies `scripts/` and `db/migrations/`.
- `scripts/render_start.sh`: applies new migrations, creates the first manager once, starts gunicorn on `$PORT`.
- `scripts/bootstrap_owner.py`: creates the first manager from `TUTORDESK_OWNER_USERNAME` / `TUTORDESK_OWNER_PASSWORD`, because hosts without a shell cannot run `flask create-owner`. Does nothing if that username exists.

## To confirm with the team

- **Exam periods** offered: "Official exams, first session" and "second session". Ralph confirms the list (TD-2).
- **Arabic and French wording** for the new screens: a native speaker should read it.
- The menu labels (Workspace, Billing…) are still English in Arabic mode, as Sandro noted. Not part of these cards.
- `.github/workflows/ci.yml` from TD-1/TD-4 is not in the repository (hidden folders were lost in the uploads), so GitHub Actions does not run yet.
