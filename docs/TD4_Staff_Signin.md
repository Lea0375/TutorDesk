# TD-4 — Staff sign-in and role assignment

**Owner:** Ralph · **Traces:** FR-18, UC-8, EX-8.1 · **Acceptance test:** TC-8.2.

## What is implemented

- Username/password sign-in at `/login` opens `/workspace` for the staff member's assigned center.
- Unknown usernames, wrong passwords, inactive accounts and unassigned roles all receive the same generic failure message and HTTP 401. No workspace is opened.
- Passwords are stored as salted scrypt hashes, using Werkzeug's password helpers. The app checks a dummy hash for unknown users too.
- An Owner/Manager can add staff accounts assigned to their own center and choose **Owner/Manager**, **Attendance staff**, or **Billing staff**.
- The `/staff` page saves a staff member's new role in PostgreSQL. A role change invalidates their existing sessions; the next sign-in uses the new saved role.
- Staff administration is blocked for Attendance/Billing users. Staff from another center cannot be listed or changed through these routes.
- A center's last active, login-enabled Owner/Manager cannot be demoted through the page.
- Sessions have random tokens, only token hashes are stored in the database, and logout revokes the server-side session. A role, center or active-status change invalidates older sessions.
- Forms have CSRF checks; the session cookie is HttpOnly/SameSite=Lax; auth responses are not cached. Configure secure cookies for HTTPS deployments.

## Role and center interpretation

“Owner/Manager” is treated as the combined administrative role from the card. Both existing TD-3 `owner` and `manager` records map to it. If the client needs a Manager who cannot assign roles, Ralph must clarify that distinction before broadening role permissions.

Administrators manage staff **within their own assigned center**. Creating a staff account assigns that center on the server; changing a submitted center ID is rejected. This implementation does not give every owner global access to all centers. A cross-center transfer policy would require explicit authorization design.

A new `access_role` column distinguishes Attendance and Billing without changing TD-3's enum. Legacy `staff` rows are left unassigned until an administrator chooses a role. Existing rows have no default password and cannot sign in until credentials are provisioned. The add-account page creates a new staff account; it does not silently merge an old row based on name/email. Existing staff rows without credentials are shown as “Not provisioned.”

The login identifier is a globally unique **username**, separate from contact email, because TD-3 permits the same email in different centers. Names are trimmed/lowercased for sign-in. Usernames allow 3–128 ASCII letters/numbers plus `. _ @ + -`.

These protections apply to the new Flask sign-in/workspace/staff routes. TD-5 and TD-22 still need to apply trusted center scoping and action-specific role permissions throughout all business-feature routes. The local standalone TD-8/TD-9 prototypes are not the authenticated staff app.

## Install after TD-1

Upload this package over the **TD-1 Flask scaffold** at the repository root. It adds migration `005_td4_staff_auth.sql`; do not edit or replay the older applied migrations.

From the repository root, use:

```bash
bash scripts/start.sh
```

The updated startup script creates a private random cookie key in the ignored `.env` file, applies new migrations via TD-1's runner, and launches the app on port 5000. Keep that file private and persistent. No new Python dependency is required beyond TD-1.

For an already running app, stop and restart after merging TD-4. For manually configured/hosted deployments, provide your own private random `TUTORDESK_SECRET_KEY` of at least 32 characters. Do not use the CI-only example key for a real deployment. Set `TUTORDESK_HTTPS=1` when serving over HTTPS; leave it unset for local HTTP.

## Create the first Owner/Manager

In another terminal at the repository root, configure the **same** database URL used by the running app. For TD-1's default local/Codespaces database:

```bash
export DATABASE_URL='postgresql://tutordesk:tutordesk_dev_pw@127.0.0.1:5432/tutordesk_dev'
.venv/bin/python -m flask --app tutordesk_app create-owner --center-name 'TutorDesk Demo Center'
```

The command prompts for full name, email, a unique username, and a password (12–256 characters) with confirmation. Password input is hidden and not printed. There is no shipped default username/password. Run once for the first owner; do not repeatedly create new centers.

If the intended center already exists, use `--center-id ACTUAL_CENTER_UUID` instead of `--center-name`. Use an email/username not already assigned to another staff record in that center. Operator access to the database is required; there is no public self-registration endpoint that grants administrator access.

## Manual acceptance demonstration

1. Open `/login`; enter the owner credentials. Verify the assigned center workspace opens.
2. Sign out. Try a wrong password and a nonexistent username separately. Both must show **“Sign-in failed. Check your credentials and try again.”** The workspace must remain inaccessible.
3. Sign in as owner, open **Staff**, and create an Attendance staff account with its own username/password. Its assigned center is shown in the form.
4. In a separate private browser window, sign in as that staff member. Check **Attendance staff** appears and `/staff` is forbidden.
5. In the owner window, change that staff member to Billing staff and save.
6. The old staff session must require sign-in again. Sign in with the same credentials; verify **Billing staff** now appears.
7. Sign out and verify the workspace redirects to sign-in.

## Tests and CI

Run against a disposable PostgreSQL test database with migrations 001–005 installed:

```bash
.venv/bin/python scripts/db_migrate.py
.venv/bin/python scripts/run_checks.py
```

The updated workflow runs the new tests and checks the built image's login page. It uses its own CI database/key. Do not run acceptance suites against the shared development database.

New tests include HTTP sign-in behavior, generic failure handling, role changes on the next login, owner-only administration, forged center/role fields, CSRF, logout-cookie replay, last-owner protection, private session-key persistence, database role/version constraints, and real PostgreSQL sign-in/role persistence/session expiry.

**Validation at preparation:** 30 unit/HTTP/configuration checks passed in the assembled TD-1+TD-4 tree. Five tests requiring real PostgreSQL were skipped here (four new auth checks plus the earlier foundation DB check). TD-3, TD-4, TD-9 and TD-10 SQL acceptance scripts passed on embedded PostgreSQL with either TD-8 migration selected separately. As in the earlier checks, only TD-3's optional pgcrypto extension declaration was skipped in the embedded runtime because gen_random_uuid is already available. Delivered TD-3 SQL is unchanged.

A real PostgreSQL/Docker/GitHub Actions run is still required before final acceptance. Browser-to-real-database sign-in has not been verified here.

References: [Werkzeug password helpers](https://werkzeug.palletsprojects.com/en/stable/utils/), [Flask cookie and CSRF guidance](https://flask.palletsprojects.com/en/stable/web-security/).
