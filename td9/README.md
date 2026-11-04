# TD-9 — Enrollment form creating one linked record

Owner: Christy. Traces: FR-1, UC-1, EX-1.1; TC-1.1 and TC-1.2.

## Behavior

The staff member enters a new student's first and last names, parent name, at least one parent contact (phone or email), class/first session, agreed tuition, currency and preferred family language. The existing class supplies the schedule; it is not retyped or copied to a separate schedule table.

One confirmation calls `create_student_enrollment` and saves the family, student and one confirmed enrollment in one transaction. These are three linked database rows, representing one enrollment. It returns an enrollment reference. The receipt shows the student, parent contact, class schedule, fee and currency. Returning to the form refreshes availability.

All fields are validated on the server and in the database. Missing contact names the **Parent contact** field and creates no enrollment, student or family. Database failure rolls back all linked writes. The form preserves entered values on validation errors.

The enrollment starts on the selected session's date in the center's timezone. It links to a class, so it also applies to later sessions of that class (not just the selected lesson). This follows the TD-3 schema and TD-8 calculation.

USD uses exact decimal values with at most two decimal places; LBP uses whole amounts. This records an agreed tuition amount, not a received payment or installment plan (TD-11 belongs to Lea).

## Added files

- `db/migrations/003_td9_enrollment.sql`: database operation and validation.
- `db/tests/td9_acceptance.sql`: acceptance and rollback checks, with isolated temporary fixtures.
- `td9/service.py`: parameterized database calls reusable by the team's eventual app.
- `td9/demo.py`: local form and enrollment receipt, on port 8009.
- `td9/requirements.txt`: psycopg dependency (same dependency as the TD-8 preview).
- `td9/demo_seed.sql`: optional synthetic example with 19 of 20 seats occupied.
- `td9/test_td9.py`: form validation and rendering tests.

No original TD-3 or TD-8 files are replaced. The ZIP contains only TD-9 additions.

## What is intentionally separate

- **TD-10:** concurrency-safe capacity recheck at confirmation. TD-9 rejects an already full selected session, but its current check does not protect against two simultaneous requests or reserve capacity across all later sessions. Do not mark last-seat concurrency accepted yet.
- **TD-17:** lost-save/double-click reconciliation. A successful POST redirects to a receipt so a normal browser refresh is safe. Repeated confirmations or a lost response are not yet idempotent.
- **TD-4/TD-5:** production sign-in, roles and center isolation. The local preview runs only on 127.0.0.1 with an explicitly configured center; it is not a production staff application. In the final app, the center must come from the authenticated staff member. Never trust a browser-supplied center ID.
- This form creates a **new** student and family. It does not guess existing identities or merge families based on shared names/phone numbers. Existing family/student selection can be integrated with the team's profile UI later.
- The eventual app framework/routes are not yet in the supplied repository; the standalone preview is the working local interface for this task.

## Add to GitHub now

1. Extract `TD9_Christy_Files.zip`.
2. Use a branch based on the latest group code that includes TD-8. If TD-8 is still on your unmerged branch, add TD-9 there; otherwise create `td9-christy-enrollment` from main.
3. At the repository root choose **Add file → Upload files** and drag the extracted **Documents** folder.
4. Verify the paths start with `Documents/tutordesk/`.
5. Commit: `TD-9: add linked student enrollment form and validation`.
6. Use your group's review/merge process. Do not upload virtual environments or __pycache__.

You can defer the Docker commands below until TD-10 is ready.

## Test later with the group database

From `Documents/tutordesk`, start the TD-3 database:

```bash
docker compose up -d db
docker compose exec db pg_isready -U tutordesk -d tutordesk_dev
```

Wait until it reports accepting connections. A brand-new database automatically runs migrations from the migrations folder in filename order. An existing database requires applying each NEW migration once. With TD-3 and TD-8 already installed, apply TD-9:

```bash
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < db/migrations/003_td9_enrollment.sql
```

Skip this if 003 already ran automatically. Keep only the TD-8 migration your team adopted: `002_td8_available_places.sql` OR `002_td8_availability.sql`, not both. TD-9 works with either version because it only uses the shared `available_places` result. It does not need you to replace TD-8.

Run the acceptance script:

```bash
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < db/tests/td9_acceptance.sql
```

It checks 19/20 → one enrollment → 0 free seats; linked names/contact/schedule/fee; missing parent contact with no writes; missing required fields; full/invalid/cancelled/held/other-center sessions; exact fee precision; valid email-only contact; and rollback when the final insert fails. Fixture records roll back at the end.

## Optional local form demo

Load the synthetic demo ONCE in a disposable local database:

```bash
docker compose exec -T db psql -U tutordesk -d tutordesk_dev -v ON_ERROR_STOP=1 < td9/demo_seed.sql
python3 -m venv .venv-td9
source .venv-td9/bin/activate
python3 -m pip install -r td9/requirements.txt
export DATABASE_URL='postgresql://tutordesk:tutordesk_dev_pw@localhost:5432/tutordesk_dev'
export TD9_CENTER_ID='88f374c7-25a0-12e4-d28d-b999b1eef41c'
python3 td9/demo.py
```

Open http://127.0.0.1:8009.

1. Leave phone AND email empty, enter the remaining details, and confirm. The page names Parent contact and saves nothing; the other values remain filled in.
2. Add parent contact. Choose **Math — 19 of 20 enrolled**, enter a valid agreed fee and confirm.
3. The receipt shows the linked information and schedule. Follow the return link: that Math session has zero places and cannot be selected again.
4. Refresh the receipt: it does not create another enrollment.

For real local data, set TD9_CENTER_ID to that center's UUID instead of the demo value. Ctrl+C stops the preview. If DATABASE_URL uses a different local port or credentials, use the group's values.

Python checks (after installing requirements):

```bash
python3 -m unittest discover -s td9 -p 'test_*.py' -v
```

## Validation completed here

The TD-9 SQL checks passed on embedded PostgreSQL (PGlite) against each TD-8 function variant in separate fresh databases. Existing TD-3 checks passed, and the earlier TD-8 acceptance suite also passed with its matching migration. Only the pgcrypto extension declaration was skipped in that test runtime because gen_random_uuid is built in; delivered TD-3 files are unchanged. Eight Python form/receipt checks passed.

A live Docker/PostgreSQL 16 form-to-database run is deferred, as requested, until TD-8, TD-9 and TD-10 are ready. Production app integration and client acceptance remain pending.
