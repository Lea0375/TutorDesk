# Ralph — TD-4 handoff

1. Start with the branch containing the **TD-1 Flask foundation** and existing TD-3/8/9/10 SQL. Create branch `td4-ralph-staff-signin`.
2. Extract/upload this package at the **repository root**, including the hidden `.github` folder and `.env.example`. It is not a Documents-only upload.
3. This package adds migration 005, authentication modules/templates, tests and setup documentation. It replaces TD-1's `tutordesk_app/__init__.py`, home template, `scripts/start.py`, `scripts/run_checks.py`, `.github/workflows/ci.yml` and `.env.example`. Review/merge those files if Ralph or another teammate has changed them since TD-1; preserve unrelated work.
4. Suggested commit: `TD-4: add staff sign-in, center assignment and role management`.
5. Follow `docs/TD4_Staff_Signin.md` to start the app, create the first owner with a private password, and demonstrate each acceptance criterion.
6. Check the real GitHub Actions run. The new PostgreSQL tests and existing concurrent tests must pass there before calling TD-4 accepted.

No default owner credentials, private `.env`, virtual environments or database dumps are in this package. The CI key is clearly test-only and must not be reused for the real app.

Ralph should confirm the combined Owner/Manager administrative role and own-center administration policy. This package does not claim TD-5 or TD-22 are complete across the other business features.
