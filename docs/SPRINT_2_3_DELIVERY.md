# Sprint 2 and 3 delivery

Scope: stories assigned to Ralph Issa in TD Sprint 2 (ID 4) and TD Sprint 3 (ID 5), integrated with main `d2ea6812906a9298eb1881ceb9e6b197d063e07f` (including the new attendance routes). TD-37 is a stretch backlog item with no sprint and is excluded. The separate UI redesign/email-code prototype is not included.

## Stories and evidence

| Story | Implementation | Validation |
|---|---|---|
| TD-22 — role permissions | Explicit default-deny policy for every center endpoint; financial API access restricted; saved fee notices hidden/denied for attendance staff; family sessions cannot enter staff routes. | `test_sprint_security.py` enumerates actual route methods, `test_billing_role_matrix.py` enumerates the independent Billing API. Existing role tests remain. |
| TD-23 — reference-size data | `scripts/seed_reference.py`: primary center with 500 confirmed students, 50 classes, 10 staff and 12 monthly installments per enrollment; second center has its own accounts/classes/records. Both main and Billing databases can be populated with matching IDs. | `test_sprint_postgres.py` checks counts, repeatability, credential preservation and separate Billing records using disposable PostgreSQL databases. |
| TD-38 — family accounts | Owner-only provisioning from family profile, hashed passwords, opaque revocable sessions, credential-change invalidation, independent family sign-in and logout, TD-39 registered. No email provider is needed. | Unit HTTP tests plus PostgreSQL integration checks for sign-in, expiry/version resolution, provisioning, logout, staff denial and cross-family isolation. |
| TD-30 — cross-center security | Main data/API/detail/write/printable-statement isolation coverage, family same-center/other-center isolation, Billing empty non-disclosing cross-center responses under its existing API contract. | Existing `test_center_scope.py`, `test_center_postgres.py`, `test_family_portal_postgres.py`, new `test_sprint_security.py` and `test_sprint_postgres.py`. No fake export endpoint is introduced: printable statements are the existing export surface. |
| TD-31 — hosted demo | Coordinated `compose.demo.yaml`, deployable application image, deterministic demo seeding and `scripts/smoke_hosted.py`. | Hosting acceptance requires deploying this branch with dedicated persistent demo databases and passing the hosted smoke check. Source files or a local preview alone do not prove hosted readiness. |

## Run the complete Docker demo

Use a separate folder/checkout for the branch. Docker Compose v2 is required. Set these values privately in your shell or a gitignored `.env` (do not commit them):

- `DEMO_DATABASE_PASSWORD`: a URL-safe random database password (hex characters avoid URL escaping issues).
- `TUTORDESK_SECRET_KEY`: a random secret of at least 32 characters for website sessions.
- `TUTORDESK_JWT_SECRET`: a separate random secret of at least 32 characters shared by web and Billing.
- `TUTORDESK_DEMO_PASSWORD`: a private demo-account password of 12–256 characters.

```bash
docker compose -f compose.demo.yaml up -d --build --wait
docker compose -f compose.demo.yaml --profile setup run --rm seed
```

Open `http://127.0.0.1:5000/login`. Main and Billing use separate PostgreSQL databases and dedicated persistent volumes; only the web port is exposed locally. Repeat seeding adds missing deterministic records and does not overwrite existing passwords/paid plans or delete data. It refuses a main database containing non-reference centers, or a Billing database containing another center's enrollments. Never seed production or a shared development database.

| Persona | Jounieh account | Beirut account |
|---|---|---|
| Manager | `jounieh.staff1@demo.tutordesk.test` | `beirut.staff1@demo.tutordesk.test` |
| Attendance | `jounieh.staff2@demo.tutordesk.test` | `beirut.staff2@demo.tutordesk.test` |
| Billing | `jounieh.staff3@demo.tutordesk.test` | `beirut.staff3@demo.tutordesk.test` |
| Parent | `jounieh.family1@demo.tutordesk.test` | `beirut.family1@demo.tutordesk.test` |

Use the private password supplied during first seeding. Parents enter `/family/login`. No actual email inbox or verification provider is involved. These are separate center accounts; the published baseline does not have the unapproved preview's center-switcher toolbar.

To stop without deleting data:

```bash
docker compose -f compose.demo.yaml down
```

Do not add `-v` unless deliberately discarding this dedicated demo's data. Every code deployment must retain database storage.

## Provision a real family account

Sign in as Owner/Manager, open Families → the family → Manage family login. Choose a unique login name (an email-shaped login is supported) and initial password. Share them privately with that parent. Saving again replaces credentials and invalidates existing family sessions. Account and center IDs come from the authenticated manager and selected existing family, not posted fields. The family portal remains read-only and uses TD-39's center + family scoped queries.

The new additive migration is `030_td38_family_auth.sql`. Run the existing migration runner; never edit old applied files, reset the schema or use the separate draft `030_email_access.sql` from the UI prototype. If that prototype is adopted later, reconcile the two authentication designs and migration numbering first.

## Hosted demo rollout

The current Render website is an existing deployment; this branch does not silently repoint it or replace its database. To validate TD-31:

1. Deploy the main root Dockerfile and `services/billing/Dockerfile` as separate services, using dedicated persistent demo PostgreSQL databases. The main startup already applies migrations. Billing startup applies its own migrations. Keep both database URLs private and configure TLS according to the hosting provider.
2. Web configuration: `DATABASE_URL`, `TUTORDESK_SECRET_KEY`, `TUTORDESK_HTTPS=1`, `BILLING_URL` (the reachable Billing base URL), and `TUTORDESK_JWT_SECRET`. Billing configuration: its own `DATABASE_URL` and the matching `TUTORDESK_JWT_SECRET`.
3. Run `scripts/seed_reference.py --allow-demo-seed` as a one-time trusted operation with `DATABASE_URL`, `BILLING_DATABASE_URL` and `TUTORDESK_DEMO_PASSWORD` pointing only to the dedicated demo databases. The web application does not need Billing database credentials for normal operation. No database URLs/passwords belong in GitHub files.
4. Run `python scripts/smoke_hosted.py https://YOUR-DEMO-HOST` with the private demo password set. It checks readiness, manager access to classes/billing, parent access to children, and logout. Only then record the hosted URL and evidence on TD-31.
5. Demonstrate denied attendance billing requests, parent access isolation and persistence after restart. Do not mark these stories Done solely because files were uploaded.

The combined Compose setup supports local integration and Docker hosting. Kubernetes rollout belongs to the subsequent team deployment task; Compose files alone do not demonstrate Kubernetes.

## Test execution

```bash
pip install -r requirements-dev.txt
python -m pytest -q
node --test tests/test_save_recovery.js
```

Without database variables, PostgreSQL tests are explicitly skipped. The new GitHub Actions workflow provisions two disposable PostgreSQL databases via `SPRINT_DATABASE_URL` and `SPRINT_BILLING_DATABASE_URL`, runs the integration assertions and builds the application image. It does not connect to any team/production database or deploy automatically.

Local PostgreSQL integration and Docker execution were not available in the implementation environment. The latest GitHub Actions run is the source of truth for those checks, and the hosted smoke check is separately required. Do not claim a skipped test or an unrun deployment as passed.

## Implementation-session results

- Local Python suite: 228 passed, 93 skipped (database-dependent checks).
- Existing JavaScript save-recovery suite: 5 passed.
- Translation catalog check: no problems. Python compilation and whitespace checks passed.
- GitHub branch: `TD-22-23-30-31-38-sprint-delivery`. The connector now has repository access; completed source and integration checks are being published on this branch. The separate UI prototype is excluded.
