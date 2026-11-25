# TD-16 — Book a makeup linked to an absence

Owner: Christy. Traces: FR-6, FR-4, EX-3.2, EX-3.3.

## Install

Extract the changes ZIP and upload its contents to the repository root, preserving the folder paths. Replace the three existing files when GitHub asks. Do not upload the outer ZIP as a project file.

Existing setup and requirements stay the same. Apply the new migration with:

```bash
python scripts/db_migrate.py
```

Use the existing database setup instructions if your database predates the migration receipt runner. Do not replay migrations 001–007 on a populated database.

Sign in as Owner/Manager or Attendance staff. Select **Makeups** in the navigation, then open an absence and confirm an available lesson. Billing staff cannot use these pages.

## Acceptance criteria

- TC-3.1: A compatible occurrence with space is booked in one transaction. The makeup retains the absence and student links, appears in the absence's history, and consumes one seat.
- TC-3.3: A full occurrence creates or retains one pending record with no reserved destination. If no compatible occurrence has space, the page shows Makeup pending and offers Keep makeup pending. Pending can later be promoted using the same record.
- TC-3.4: An existing booked makeup is returned and displayed. Repeated or concurrent requests cannot create a second active makeup for that absence. Completed makeup consumes the entitlement.

Compatibility uses the A1 proposal already in TD2/docs/decisions/TD2_rules.md: trimmed/case-insensitive subject and level, both configured, matching Bac track (including both unset), scheduled future occurrence. Students already enrolled in the destination occurrence are excluded. The original missed occurrence is excluded. Ralph still needs to confirm the proposed A1 decision.

An absence row lock serializes requests for the same absence. The destination occurrence/class locks and TD-10 triggers serialize capacity changes and confirmations. Every query is scoped to the center resolved from the signed-in session. Existing CSRF protection applies.

## Tests without Docker on your laptop

Uploading these files adds **TD-16 makeup booking tests** under GitHub → Actions. Push the changes and open that run. It applies migrations to a temporary PostgreSQL 16 service and runs the page, database, concurrency and SQL acceptance tests. GitHub hosts that database.

With a disposable PostgreSQL test database locally:

```bash
python scripts/db_migrate.py
python -m pytest tests/test_makeups.py tests/test_makeup_postgres.py -v
```

The new SQL acceptance file is also included in scripts/run_checks.py.

## Scope and dependencies

This uploaded version has the attendance table but no TD-14 attendance entry screen. The Makeups list reads real rows marked Absent by that feature. No absences are fabricated and unmarked/present rows are ineligible. The booking page includes history for the chosen absence. The separate TD-15 student-wide attendance history can read these same makeup records when implemented.

Rescheduling and cancellation controls are outside this card's supplied booking acceptance criteria and are not added here. No other sprint cards have been implemented or marked Done.

## Verification in this workspace

See TD16_VALIDATION.md for the exact checks and their limits. A green GitHub Actions run is required to confirm the networked PostgreSQL and concurrent tests on the uploaded branch.
