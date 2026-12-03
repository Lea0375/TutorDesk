# TutorDesk interface release

This release integrates the reviewed visual design into the real Flask application.
It does not change the database schema or activate new microservices.

- Workspace appears first; Attendance remains available to authorized staff.
- Staff and family access still require their existing credentials. No public role
  selector, demo manager bypass, or simulated email-verification flow is included.
- Account displays the center and permissions resolved from the real session.
  Another center requires an account assigned to that center; this release does
  not grant multi-center memberships or move an account between centers.
- Classes use six cards per page with server search; each class has a separate
  schedule with twelve sessions per page. Previous/Next links work without JS.
- Deterministic back links, responsive forms, list search, a password visibility
  button, appearance preference, accessible labels and unsaved-form warnings are
  shared across feature screens. First-name greetings retain full account names
  in the account menu.
- Existing save reconciliation, CSRF, server permissions and center scoping stay
  authoritative. Family accounts can see only their own children.

## Release verification

Run `python -m pytest -q` and `node --test tests/test_save_recovery.js`.
GitHub Actions also exercises PostgreSQL, the four-service Compose deployment,
Kubernetes, the complete TD-33 scenario, and restart persistence.

Render can deploy this release with only Billing and Documents configured.
Leave IDENTITY_URL and ACADEMIC_URL unset until the existing-data migration and
cutover have been separately tested and approved by the hosting teammate.
Existing accounts and database contents do not need to be recreated for this UI.

After Render reports the deploy live, verify `/`, `/login`, `/family/login`,
`/static/ui.css`, and `/static/ui.js`; sign in as staff and family; check Classes
pagination, session schedules, attendance, enrollment, billing and sign-out.
