# TutorDesk

Staff tools for a tutoring center: classes, enrollment, attendance and family billing.

**Stack:** Python 3.12, Flask 3.1, PostgreSQL 16, psycopg 3, pytest, GitHub Actions. The existing TD-3 schema and TD-8/9/10 SQL remain the source of truth. Flask adds a small app scaffold without replacing those tables or introducing an ORM migration system.

This TD-1 foundation serves a starter page and database health endpoints. The feature interfaces already supplied for TD-8/TD-9 remain in their task folders; integrating all staff screens and login is later feature work, not a completed feature of this scaffold.

## Try the staff UI with no Docker

This runs the real app on an embedded PostgreSQL with invented data. Everything stays in the git-ignored `.demo` folder.

```bash
python -m pip install -r requirements-demo.txt
python scripts/demo.py
```

Open http://127.0.0.1:5000. The command prints random sign-ins for an owner, attendance staff, billing staff and an owner at a second center (also saved to `.demo/credentials.txt`). Use `python scripts/demo.py --reset` to start again with fresh data. Never point it at the shared database.

Screens: Today, Classes, Enrollment, Families, Billing and Staff. They are Flask templates in `tutordesk_app/templates`, styled by `tutordesk_app/static/tutordesk.css`, with no build step. Navigation follows the signed-in role; the server still enforces every permission.

## Fast start — no Docker installation on your laptop

1. Open the **existing group GitHub repository** on the branch containing TD-1 and the team's SQL files.
2. Choose **Code → Codespaces → Create codespace**. Use the supplied `.devcontainer` configuration; it supplies Python and Docker inside the Codespace.
3. In the Codespaces terminal, at the repository root, run:

```bash
bash scripts/start.sh
```

The command installs dependencies in `.venv`, starts a local PostgreSQL container, applies the selected team migrations, and launches Flask on port **5000**. Open port 5000 in the Codespaces **Ports** tab, keeping visibility **Private**. Stop the web server with Ctrl+C.

Verify both:

- `/` displays TutorDesk.
- `/health/ready` returns `{"status":"ready"}`. `/health/live` only checks that the server is running.

**Fresh-clone target:** under 15 minutes after Codespaces becomes available, with package/image downloads working. This target must be timed and confirmed by a teammate; it has not been measured on the group's GitHub environment yet.

For a laptop with Python 3.10+ and Docker Compose v2 already installed, clone the repository and run the same command. Windows users can use Codespaces or WSL. A port conflict on 5432 usually means the earlier TD-3 container is already running; stop that local container or configure another POSTGRES_PORT and matching URL. Do not delete its data volume.

The root `compose.yaml` uses its own local volume and a migration runner. It does not change the older `Documents/tutordesk/docker-compose.yml`. For the TD-1 path, use the root setup rather than starting both database containers.

## One TD-8 migration, not both

Two versions of TD-8 exist in the supplied working copy. They define the same function with incompatible return types. `scripts/db_migrate.py` selects **one**:

- Default: `002_td8_available_places.sql`, if present.
- Otherwise: `002_td8_availability.sql`, if present.
- Set `TD8_MIGRATION=002_td8_availability.sql` in your private environment if that is the version the team adopted.

It then applies the other SQL files by filename order. Migration receipts/checksums live in `tutordesk_meta`, outside the center-scoped public schema. Re-running setup skips applied migrations; changed applied SQL is rejected. Add a new migration instead of editing one already installed.

## An existing database

If `DATABASE_URL` is configured, setup uses that database and does not start Docker. Copy `.env.example` to a private `.env` or set the variable in Codespaces secrets. Never commit credentials.

For a pre-TD-1 database, the runner refuses to replay an untracked existing schema. Ralph must check which migrations really ran, then record **only those files**, for example:

```bash
.venv/bin/python scripts/db_migrate.py \
  --record-applied 001_init_schema.sql \
  --record-applied 002_td8_available_places.sql \
  --record-applied 003_td9_enrollment.sql \
  --record-applied 004_td10_capacity_guard.sql
```

Use the actual selected TD-8 filename, and omit any file not already applied. The runner applies the remaining files. Recording a migration is a manual assertion about this existing database; it does not verify its historical execution. If uncertain, use a new empty development database instead of recording guesses.

## Shared development database — Ralph's setup step

A local container, a separate Codespace, and CI's PostgreSQL service are **different databases**. They do not become shared by having the same database name.

Ralph must provision **one team-accessible PostgreSQL 16 development database** with persistent storage, using the team's hosting account/server. This package does not create a hosted database or hosting account. Ralph should confirm network access and require TLS for remote connections, then give all five members the same `SHARED_DATABASE_URL` privately. Use synthetic data. Keep the shared database separate from automated test databases.

After the host/database exists, Ralph runs from the repository root:

```bash
export SHARED_DATABASE_URL='postgresql://USER:PASSWORD@HOST:5432/tutordesk_dev?sslmode=require'
export DATABASE_URL="$SHARED_DATABASE_URL"
.venv/bin/python scripts/db_migrate.py
.venv/bin/python scripts/shared_db.py --initialize
```

For an existing database, first use the explicit recording procedure above. All teammates then run:

```bash
.venv/bin/python scripts/shared_db.py
```

Every member must see the **same Shared dev database ID** and record it in `docs/team-onboarding.md`. The ID is safe to record; the connection URL/password is not. To run the app against the shared database, set `DATABASE_URL` to that URL before `bash scripts/start.sh`. Stop the app before switching databases.

## Build and test

Unit checks without a database:

```bash
.venv/bin/python -m pytest tests/test_foundation.py tests/test_migration_plan.py -q
```

For all available checks, set DATABASE_URL to a **disposable local/test database**, initialize it with the migration runner, then run:

```bash
.venv/bin/python scripts/db_migrate.py
.venv/bin/python -m build
.venv/bin/python scripts/run_checks.py
```

Do not use the shared database for this test command. It runs foundation tests, the TD-3/TD-9/TD-10 SQL acceptance scripts present in this branch, TD-8/TD-9 Python display/form tests, and TD-10's real concurrent test suite. Files absent from a branch are reported explicitly, not claimed as passed.

The legacy clamped-availability TD-8 SQL fixture deliberately overbooks a class; migration 004 correctly prevents that setup. Do not run that legacy fixture after 004 or disable capacity triggers. TD-9/TD-10 acceptance checks validate the combined post-004 booking behavior.

## Automatic CI and visible results

`.github/workflows/ci.yml` must be at the **repository root**, not inside Documents. On every push (including main), pull request, or manual run, GitHub Actions:

1. Starts an isolated PostgreSQL 16 service.
2. Installs dependencies and applies the migration plan.
3. Builds a Python source distribution and wheel.
4. Runs foundation, SQL, form and concurrent tests available in the branch.
5. Builds a runnable Docker image and checks the actual app/readiness URLs.
6. Uploads the foundation test report.

Open the repository's **Actions** tab → **TutorDesk build and tests** → the latest run. Green means the job passed; red means a step failed. Open the failed step to see details. A workflow file being uploaded is not evidence of a passing run. Record the first actual green run's link in the onboarding document.

CI uses its own short-lived database, never the shared development URL. Dependency/image downloads require GitHub runner internet access. Actions must be enabled for the repository.

## Team and first commits

Use the group's existing repository and each member's own GitHub account. Ralph checks collaborator access. By day 3, Christy, Ralph, Sandro, Mikael and Lea each push at least one real contribution and record its commit link in `docs/team-onboarding.md`. Do not create commits under another member's identity or backdate them to imply the deadline was met.

Suggested first contribution: verify setup, then fix a specific documentation issue or add your own setup-result entry. Each member commits and pushes that change personally. Ralph checks the **Commits** list and verifies the five distinct contributors.

## Acceptance status at handoff

| TD-1 criterion | Evidence / remaining work |
| --- | --- |
| Repository created | Reuse the existing TutorDesk repository; Ralph confirms collaborators and final branch. |
| Stack chosen/scaffolded | Flask + PostgreSQL scaffold and build files supplied. Team adoption still needs agreement. |
| Fresh clone runs in <15 minutes | One-command setup supplied; a teammate must time a clean run and verify readiness. |
| Push triggers visible build/tests | Workflow supplied; first real green GitHub Actions run pending. |
| One shared dev database | Configuration and same-database verification supplied; host/URL provisioning and five connection checks pending. |
| All five members push by day 3 | Requires the five members' own commits and actual date/commit evidence. Not completed by generating these files. |

Public documentation: [Flask testing](https://flask.palletsprojects.com/en/stable/testing/), [GitHub PostgreSQL service containers](https://docs.github.com/en/actions/tutorials/use-containerized-services/create-postgresql-service-containers), [Codespaces port forwarding](https://docs.github.com/en/codespaces/developing-in-a-codespace/forwarding-ports-in-your-codespace).
