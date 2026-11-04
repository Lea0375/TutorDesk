# TD-8 — Show available places per class occurrence

Owner: Christy. Built against the TD-3 database supplied in TutorDesk-main.zip.

## What this adds

- `db/migrations/002_td8_availability.sql`: live availability view and center-filtered query function.
- `db/tests/td8_acceptance.sql`: isolated acceptance tests; fixtures roll back.
- `td8/demo.py`: optional local preview page at http://127.0.0.1:8008.
- `td8/demo_seed.sql`: optional synthetic sample data, only for a local demo database.
- `td8/requirements.txt` and `td8/test_demo.py`: preview dependency and display tests.

The original TD-3 migration, tests and Docker configuration are unchanged.
No Django, frontend framework or production authentication choice is imposed.

## Rules

Available places = class.max_enrollment - confirmed enrollments - booked makeups.

- Enrollments belong to the class and count for its sessions within the enrollment's date range.
- Only `enrollments.status = 'confirmed'` counts. `withdrawn` and `completed` do not count.
- Dates `enrolled_on` and `ended_on` are inclusive, evaluated in the center's timezone.
- Only `makeups.status = 'booked'` counts (the schema's equivalent of a confirmed makeup).
- Each makeup affects only its destination occurrence. Pending, cancelled and completed makeups do not reserve a seat.
- Absence alone does not free an enrolled student's place.
- Counts are computed separately, avoiding multiplication from joins.
- Negative availability displays as zero; `is_overbooked` exposes inconsistent data.
- Cancelled and held sessions retain their counts but the preview shows their status rather than offering seats.
- These status/date interpretations follow the current schema; confirm them with Ralph before merge.

## Run with the existing project

Open a terminal in `Documents/tutordesk` (the directory containing docker-compose.yml).
Docker must already be installed and running, as required by TD-3.

```bash
docker compose up -d db
docker compose exec db pg_isready -U tutordesk -d tutordesk_dev
```

If the second command says the database is not ready, run it again once startup finishes.
For a new database, Docker runs migrations 001 and 002 automatically.
For an existing TD-3 database, apply the new migration ONCE:

```bash
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < db/migrations/002_td8_availability.sql
```

Skip that command if 002 already ran. Do not rerun 001 or delete the database volume.

Run the database checks:

```bash
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < db/tests/td3_acceptance.sql
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < db/tests/td8_acceptance.sql
```

## Optional local preview

Use real local data, or load the synthetic sample below ONCE in a disposable local demo database:

```bash
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < td8/demo_seed.sql
python3 -m venv .venv-td8
source .venv-td8/bin/activate
python3 -m pip install -r td8/requirements.txt
export DATABASE_URL='postgresql://tutordesk:tutordesk_dev_pw@localhost:5432/tutordesk_dev'
export TD8_CENTER_ID='a1173042-2b9f-ae1e-9ae7-c0a1317d6c0b'
python3 td8/demo.py
```

Open http://127.0.0.1:8008. The two Math sessions show **2 available** each.
Use your actual center UUID instead of TD8_CENTER_ID above if not using the sample.
Stop the preview with Ctrl+C. It is a local development preview with a configured center, not the team's production app or staff login.

To demonstrate AC2, in another terminal at Documents/tutordesk run:

```bash
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 <<'SQL'
INSERT INTO makeups (center_id, student_id, missed_attendance_id, makeup_occurrence_id, status)
VALUES (md5('td8-center-a')::uuid, md5('td8-student-19')::uuid,
        md5('td8-absence-19')::uuid, md5('td8-occ-1')::uuid, 'booked');
SQL
```

Refresh the page: Nov 5 Math shows **1 available**, Nov 12 still **2 available**.
This sample insertion is intended once; a second insertion is rejected by the existing one-active-makeup-per-absence constraint.

Display tests:

```bash
python3 -m unittest discover -s td8 -p 'test_*.py' -v
```

## Integrating into the team's future app

Query using bound parameters (example in Python/psycopg):

```python
cur.execute(
    "SELECT * FROM get_occurrence_availability(%s, %s)",
    (authenticated_staff.center_id, occurrence_id),
)
```

With one argument the function lists all occurrences for the center, ordered by time.
No matching center/session returns no row. Show class_name, starts_at and available_places (or Full); suppress booking for cancelled/held sessions.

TD-5 must obtain the center from the signed-in staff member and enforce access. The view is not a row-level authorization policy, and a caller with general database access can query all centers. Do not expose arbitrary SQL or accept an unchecked browser center ID.

TD-8 is a live display, not a reservation. TD-10 must lock/recheck capacity at confirmation to prevent a last-seat race. The final app's route/page integration remains dependent on the team's app code.

## Validation performed

The original TD-3 acceptance script and the new TD-8 script both passed on embedded PostgreSQL (PGlite); the optional pgcrypto extension declaration was skipped only in that validation runtime, which already supplies gen_random_uuid. Delivered TD-3 files were not edited. The four Python display tests passed. Docker/PostgreSQL 16 execution and a live browser-to-database demo were not available in the authoring environment; run the commands above in the team's Docker setup before final Jira acceptance.

## Add to GitHub

1. Create branch `td8-christy-availability` from the latest `main`.
2. At the repository root, choose **Add file → Upload files**.
3. Extract TD8_Christy_Files.zip and drag its **Documents** folder into the upload area. Paths must start with `Documents/tutordesk/`. The archive contains only additions, not replacements of TD-3.
4. Commit with message `TD-8: calculate and preview occurrence availability`.
5. Open a pull request into `main`; ask Ralph to review and accept it.
6. Do not upload virtual environments, __pycache__, credentials, or a local database.

Suggested PR description:

Adds per-occurrence availability from confirmed enrollments and booked makeups using the existing TD-3 schema. Includes a center-filtered query function, rollback-only acceptance checks, and an optional local preview. TD-3 regression and TD-8 checks passed on embedded PostgreSQL; four display tests passed. Run the supplied Docker commands before acceptance. Final app integration awaits the team's application code; TD-10 handles confirmation locking.
