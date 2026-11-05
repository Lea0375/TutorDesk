# TD-5 — Signed-in center isolation

**Owner:** Ralph · **Traces:** FR-18, NF-1, EX-8.3 · **Acceptance:** TC-8.1 and direct foreign-record requests.

## Implementation

The server resolves the staff member through TD-4's stored session, including their current center and role. Every new business route uses a common hook to construct a `CenterRepository` bound to that center. Browser query parameters, JSON, hidden fields or cookie claims cannot choose a different center.

All record reads and updates include `WHERE center_id = signed_in_center` and, for a specific record, `AND id = requested_id`. Related joins include the same center. Billing aggregates only the center's families and their matching installments. SQL table/column identifiers come from a fixed allowlist, not user input.

A valid UUID belonging to another center gets the same **404 Not found** response as a nonexistent UUID. The response never includes the record's contents. Cross-center updates affect no row. Enrollment confirms the destination occurrence belongs to the signed-in center before saving; TD-9's SQL function independently enforces the center again.

No database migration is needed for TD-5. TD-3's composite foreign keys continue to reject references across centers. This package implements application query scoping, not PostgreSQL row-level-security policies.

## Routes covered

| Route | Behavior |
| --- | --- |
| `/billing` | Owner/Manager and Billing staff see only their center's family balances, with separate exact USD/LBP values. |
| `/billing/families/<id>` | Scoped contact/installment details; foreign/missing family → identical 404. |
| `/classes` | TD-8 availability scoped to the session's center. |
| `/enrollment` | Authenticated TD-9 form, restricted to Owner/Manager and Attendance staff; destination checked in the same center. |
| `/enrollments/<id>` | Scoped enrollment receipt and related student/family/class details. |
| `/api/<resource>` | Authenticated, center-filtered list; up to 100 records/page, with a cursor. |
| `/api/<resource>/<id>` | Authenticated, center-filtered record detail. |
| `PATCH /api/families/<id>` | Owner-only, scoped contact/name/language edits. |
| `PATCH /api/students/<id>` | Owner-only, scoped name edits. |
| `PATCH /api/classes/<id>` | Owner-only, scoped capacity edit; TD-10 still rejects unsafe reductions. |

The read-resource allowlist is: families, students, classes, occurrences, enrollments, attendance, makeups, tuition-plans, installments, payments and allocations. Financial resources require Owner/Manager or Billing staff. Credentials, sessions and arbitrary database tables are not API resources. JSON money values are strings to preserve exact decimals; dates/times use ISO strings.

TD-4's workspace/staff routes already use the resolved center and retain their own guards. Initial username lookup and random-token verification are authentication-boundary operations performed before a trusted center is known; they do not return another center's business data. The trusted first-owner CLI remains an operator tool, not a public endpoint.

## Relationship to teammates' work

This connects the existing TD-8 calculation and TD-9 enrollment rules to the authenticated Flask app on port 5000, retaining TD-10's database capacity guard. The original local standalone prototypes remain unchanged for reference; use the signed-in Flask routes when demonstrating TD-5.

The billing screens are scoped read views for this acceptance criterion. Payment creation, attendance/makeup actions, full statements and other future feature workflows remain their owners' tasks. TD-22 will complete the full action-permission matrix.

Future business endpoints must register the same `signed_in_center` hook, use `g.center_data` (or equally explicit scoped queries), and add a known-foreign-ID test. The route-coverage test fails if a new business endpoint lacks the hook. It does not automatically inspect arbitrary SQL added by another developer, so code review and real database isolation tests remain necessary.

For a new feature blueprint, register the `signed_in_center` before-request hook before registering the blueprint, then obtain its repository from `g.center_data`. Add write methods with explicit center filters and allowlisted fields. Do not use client-provided center IDs or unrestricted table names. Membership/role checks and center scoping are separate requirements.

## Setup and manual acceptance

1. Merge TD-1, TD-4 and the existing database/TD-8/9/10 work first. Upload this package at the repository root.
2. Restart using `bash scripts/start.sh`. No new dependency or migration is added by TD-5.
3. Create two test centers and an owner for each using TD-4's `create-owner` command. Use separate real test credentials, not production records. Add sample family/enrollment/billing data for both centers.
4. Sign in as the owner of Center A. Open **Billing**. Confirm only A's families/balances appear.
5. From a separate B-owner session, obtain a real B family UUID. In A's session, request `/billing/families/B_FAMILY_UUID`. Expect 404 and no B contents. Repeat with `/api/payments/B_PAYMENT_UUID`.
6. Using A's session/valid CSRF token, attempt a PATCH against a known B family/student/class. Expect 404; verify in B's session that its values did not change.
7. Try choosing a B occurrence in A's enrollment POST. Expect 404 and no new enrollment, student or family.

The automated PostgreSQL tests seed and clean up both synthetic centers for these cases. Use those tests instead of manually editing shared or real records.

## Tests

Against a disposable PostgreSQL database with migrations 001–005 installed:

```bash
.venv/bin/python scripts/db_migrate.py
.venv/bin/python scripts/run_checks.py
```

TD-1/TD-4's existing CI command automatically discovers the added tests. No workflow replacement is needed.

New checks cover all eleven read-resource types, both normal lists and known foreign IDs; Center A billing; foreign write rejection and unchanged records; forged center fields/cookie claims; foreign enrollment destinations; authentication/financial-role restrictions; exact JSON formatting; and business-route coverage.

**Validation:** 53 unit/HTTP/configuration tests passed in the assembled app. Twenty-one real-PostgreSQL tests were skipped here: 16 new two-center checks plus five earlier integration checks. Separately, 36 checks executing the actual new repository SQL passed on embedded PostgreSQL, using the team's schema and capacity/auth migrations. Only TD-3's optional pgcrypto extension declaration was omitted in that embedded runtime, as gen_random_uuid is built in; delivered SQL is unchanged.

The real Flask-to-PostgreSQL tests, Docker image and GitHub Actions run still need to pass in the group environment before final acceptance. Existing prototype files, actual GitHub branches and Jira statuses were not modified by preparing this package.
