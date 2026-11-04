# TD-10 — Transactional capacity protection

Owner: Christy. Traces: FR-4, EX-1.2, EX-2.2.
Acceptance: TC-1.3 (last-seat race), TC-2.3 (unsafe capacity reduction).

## What changes

Migration `004_td10_capacity_guard.sql` adds database triggers and functions. No original TD-3, TD-8 or TD-9 files are replaced; the TD-9 form automatically gains the protection once this migration is installed.

- Enrollment confirmations, booked makeups and changes to a class's capacity share the same class-row lock.
- The first transaction holds the lock until commit or rollback. A competing confirmation waits, then rechecks bookings before its write can commit.
- If the write would exceed capacity, PostgreSQL rejects it with a full-class message. The transaction rolls back, including any new student and family created by the TD-9 save.
- Reducing capacity below the confirmed bookings is rejected. The original capacity remains unchanged.
- The guard covers direct SQL inserts/updates, makeup status/destination changes, enrollment moves/status/date changes, and class-occurrence changes. Makeups hold a share lock on the destination occurrence so its class mapping cannot change during confirmation.
- Class enrollments apply to later sessions too: every scheduled occurrence is checked, including makeups already booked into later sessions. If no scheduled occurrences exist, the confirmed class roster is checked until sessions are created.
- Each class is locked independently; unrelated classes do not share a global lock. Moves lock old/new classes in ID order. PostgreSQL can still abort complex multi-row transactions on a deadlock or serialization conflict; the application must roll back before offering a retry.

The calculation uses TD-8's confirmed-enrollment/date rules and booked-makeup counts. Pending and cancelled makeups do not reserve places. A session at exactly its capacity is valid; one above capacity is rejected. Existing overbooked data causes the migration to fail rather than silently activating an inconsistent state.

The row write touches `classes.updated_at` when a booking changes. This serializes both bookings and capacity edits, and prevents stale successful confirmations under stricter transaction isolation. The concurrent acceptance tests use PostgreSQL's default **READ COMMITTED** isolation. At REPEATABLE READ/SERIALIZABLE a conflict may instead produce a serialization error; retry only after rollback and a fresh capacity check.

## Files

| File | Purpose |
| --- | --- |
| `db/migrations/004_td10_capacity_guard.sql` | Shared lock and capacity guards |
| `db/tests/td10_acceptance.sql` | Sequential checks; all synthetic data rolls back |
| `td10/test_concurrency.py` | Real PostgreSQL concurrent acceptance tests |
| `td10/requirements.txt` | Same psycopg dependency as TD-8/TD-9 |

## Add to GitHub

Extract `TD10_Christy_Files.zip`, then upload its **Documents** folder at the repository root, as for TD-8/TD-9. Use a branch containing the earlier tasks. Commit message:

`TD-10: guard capacity with database locks and concurrent tests`

The package contains only these TD-10 additions. It does not replace anyone's existing work.

## Install when testing all three tasks

Start from `Documents/tutordesk`, with the team's PostgreSQL database running. Migrations must be installed in this order:

1. `001_init_schema.sql` (TD-3)
2. The **one** TD-8 migration your group adopted
3. `003_td9_enrollment.sql`
4. `004_td10_capacity_guard.sql`

Do not install both `002_td8_available_places.sql` and `002_td8_availability.sql`: they define the same function with different result types. TD-9/TD-10 support either version, separately.

For a fresh database, the existing Docker configuration runs the migration files on first startup. For an existing database that already has TD-3/TD-8/TD-9, install only the new migration once:

```bash
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < db/migrations/004_td10_capacity_guard.sql
```

Skip this if 004 already ran automatically. Never delete a shared database volume to rerun migrations. If installation reports existing overbooking, reconcile those records with the team before retrying the migration.

## Sequential checks

After installation:

```bash
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < db/tests/td10_acceptance.sql
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < db/tests/td9_acceptance.sql
```

Checks include:

- 18 confirmed bookings reject a capacity change from 20 to 17; capacity stays 20.
- Reducing capacity to exactly the booking count is accepted.
- Booked makeups are counted for capacity changes.
- A pending makeup cannot become booked if the occurrence is full.
- Cancelling a makeup frees a place.
- A TD-9 save cannot overbook a later session and leaves no partial student/family records when rejected.
- Direct database writes cannot bypass the guard.

The original TD-8 test script from the clamped-availability version deliberately inserts overbooked records to test display behavior. That legacy fixture must run **before** migration 004; after 004 it is correctly rejected. Do not disable the capacity triggers to make that old fixture pass. The TD-9 and TD-10 acceptance scripts check the combined behavior after 004.

## Required concurrent test

Use a disposable local/test PostgreSQL database, with migrations 001–004 installed. Each case creates a unique synthetic center, then removes only that center's records. Existing centers are not edited.

From `Documents/tutordesk`:

```bash
python3 -m venv .venv-td10
source .venv-td10/bin/activate
python3 -m pip install -r td10/requirements.txt
export DATABASE_URL='postgresql://tutordesk:tutordesk_dev_pw@localhost:5432/tutordesk_dev'
python3 -m unittest discover -s td10 -p 'test_*.py' -v
```

Use the group's actual local credentials/port if different. Do not commit credentials or virtual environments.

The suite opens separate database connections for two simulated managers. A temporary third connection holds the target class lock; both confirmations are started concurrently, and the test verifies through `pg_stat_activity` that **both are waiting on a database lock** before releasing them. It then checks exactly one success, one full-class rejection, and the final committed booking count. Timeouts turn hangs/deadlocks into failures.

Six cases:

1. Enrollment vs enrollment: exactly one gets the last place; the rejected save leaves no orphan family/student.
2. Makeup vs makeup: exactly one books the last place.
3. Enrollment vs makeup: both compete against the same capacity.
4. Enrollment vs capacity reduction: either the enrollment wins or the reduction wins; no overbooking commits.
5. Makeup vs capacity reduction: same invariant for makeup booking.
6. Eighteen confirmed bookings reject a reduction to seventeen, keeping capacity twenty.

These are transaction/capacity tests, not staff-login tests. The two manager actions use separate application connections with the same center; TD-4/TD-5 still supply authentication, roles and trusted center selection in the final app. The database login must have the same schema/write permissions as the existing development user and visibility of its own sessions in pg_stat_activity.

## Validation status

Passed here: TD-10 sequential SQL checks, TD-3 regression checks and TD-9 acceptance checks on embedded PostgreSQL (PGlite), separately against both TD-8 function variants. The eight existing TD-9 form/receipt tests also pass. The original TD-3 migration was loaded in that validation runtime with only the optional pgcrypto extension declaration skipped, because core gen_random_uuid is available; delivered TD-3 files remain unchanged.

The real concurrent suite is provided and Python syntax checked, but **has not been executed here**: this environment has no real multi-session PostgreSQL server/Docker. PGlite sequential checks do not prove concurrency. Run the suite above during the combined Docker test before marking TC-1.3/TD-10 accepted.

After installing 004, the TD-9 README's pending-concurrency limitation is resolved by these guards. TD-17's duplicate/lost-save recovery remains a separate task. Production app integration, staff authorization and client review remain the team's integration work.
