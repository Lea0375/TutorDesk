# Owner management and account setup

Maya's two-center access is an explicit server-side grant. Other staff and
families cannot switch into those centers by changing a URL or form field.

## What managers can do

- Edit class names, subjects, levels, Bac track, exam period and capacity.
  Capacity guards remain active. A class without enrollment/lesson history can
  have its schedule corrected; a class with history requires a new class for a
  different schedule.
- Edit student names and birth dates; withdraw, complete or reactivate enrollment.
  Reactivation validates capacity. Withdrawal does not cancel an outstanding fee.
- Archive and restore classes, families and students. Active enrollments and
  booked makeups must be ended/cancelled first. Financial history remains visible.
- Permanently delete unused mistakes using a confirmation screen. The server and
  foreign keys block deletion of linked enrollment, attendance, payment, account
  and notice history. Generated sessions for an otherwise unused class may go.
- Edit/deactivate staff and disable family access. The last active owner is
  protected. Account creation no longer asks the manager to choose the user's
  password: the account holder uses a private one-use setup link (24 hours).
- Change their own password by providing the current password. Existing sessions
  and outstanding recovery links are revoked. Password hashes never appear in UI.

## Hosted demo accounts

The existing trusted bootstrap login is considered only if it is Maya Haddad's
active Owner/Manager account. The additive startup bootstrap gives that principal
an explicit second-center context and prepares `demo.attendance`, `demo.billing`,
and `demo.parent` in the original center. No public/shared password is embedded.

Maya opens **Workspace → Demo accounts**, issues each account's setup link, and
opens it in a private browser window to choose a test password. Then use staff
sign-in for the first two accounts and family sign-in for `demo.parent`.
Other deployments can create accounts through Staff and each family's profile.

Bootstrap receipts prevent edited or deleted demo records from reappearing after
restart. Existing accounts, passwords, classes and balances are never reset.

## Render release

1. Merge only after all PR checks pass. Render's existing website deployment
   runs the new additive migration `031_management.sql` during startup.
2. Billing and Documents configuration stays as it is. This release does not
   activate Identity/Academic URLs or migrate the live database into their schemas.
3. If Identity and Academic are deployed, use this release's images/code for both;
   each service applies its own new migration. Deploying an empty service is not a
   data migration. Keep the website's URLs unset until the data copy and cutover
   have been tested separately with a backup and paused writes.
4. Check Maya's Your centers page, manager editing, safe deletion, archive/restore,
   staff and family setup links, role restrictions and billing after deploy.

For the Codespace, rebuild all five application images, load them into Minikube
and roll out the updated Deployments. Preserve all PostgreSQL volumes. The new
Identity migration grants the two known reference-demo owner identities access
without reseeding or resetting any business records.


## Identity / Academic configuration for the hosting teammate

| Setting | Academic | Identity |
| --- | --- | --- |
| Source directory | `services/academic` | `services/identity` |
| Runtime | Existing service Dockerfile | Existing service Dockerfile |
| `DATABASE_URL` | Existing Render database, private value | Same database, private value |
| Schema variable | `ACADEMIC_DB_SCHEMA=academic` | `IDENTITY_DB_SCHEMA=identity` |
| `TUTORDESK_JWT_SECRET` | Same private service secret as the website | Same private service secret as the website |
| `ACADEMIC_URL` | Not needed | Newly deployed Academic URL |
| Readiness path | `/health/ready` | `/health/ready` |

This creates empty schemas; it does not copy current website accounts/classes.
Do not set the website's `IDENTITY_URL` or `ACADEMIC_URL` yet. The current Render
site must keep using its existing accounts/tables until a separately verified
existing-data import is ready. Do not use demo seed scripts on the live database.
