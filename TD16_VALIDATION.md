# TD-16 validation

Prepared against uploaded TutorDesk-main(1).zip, archive commit d65ce570458aa7188f495438adf358e84044377e. These checks were completed locally before the GitHub upload.

## Passed here

- Full Python suite: 122 passed, 59 skipped. The skips require a networked PostgreSQL instance. Four new Flask tests cover booking navigation/outcomes, full/pending, existing history, session center, authentication, roles, CSRF and invalid input.
- PostgreSQL 16.2 standalone backend: all migrations 001–008 loaded, then db/tests/td16_acceptance.sql passed. This executes real SQL booking, linked history, last-seat decrement, full-to-pending, duplicate retry, pending promotion after a cancellation, completed entitlement, incompatible destination and center isolation checks. An explicit SQL sentinel confirmed the acceptance script finished.
- For this standalone validation only, the pgcrypto extension declaration was omitted from the input to migration 001 because the bundled PostgreSQL has no extension package. gen_random_uuid() is built into PostgreSQL 16. No delivered migration was modified for that workaround.

## Included for GitHub, not executed here

- Fifteen real client/server PostgreSQL tests in tests/test_makeup_postgres.py, including two simultaneous-confirmation cases, compatibility, timing, eligibility, isolation and the three acceptance criteria.
- Server sockets are blocked in this workspace, so psycopg integration/concurrency tests could not run here. The added GitHub Actions workflow provisions a standard PostgreSQL 16 service, applies the unmodified migrations and runs those tests plus the SQL acceptance file.

## Scope

The provided ZIP predates TD-14's attendance screen. Booking reads actual Absent attendance rows and shows makeup history for the chosen absence. It does not implement attendance entry, student-wide history, rescheduling or cancellation screens. Compatibility follows the existing proposed A1 document and needs Product Owner confirmation as already recorded there.
