# Ralph — TD-5 handoff

Apply this package **after TD-1 and TD-4**, with the group's TD-3/8/9/10 database code present.

1. Create branch `td5-ralph-center-isolation` from the latest combined code.
2. Upload the package at the **repository root**. It adds the center-bound data layer, routes, templates and tests.
3. It replaces TD-4's `tutordesk_app/__init__.py` to register the routes and `templates/auth_base.html` to add navigation. Merge these two files carefully if someone has changed them since TD-4; preserve unrelated edits. No older SQL or prototype files are replaced.
4. Suggested commit: `TD-5: scope business reads and writes to the signed-in center`.
5. Restart the app and inspect the actual GitHub Actions result. The added PostgreSQL tests are discovered by the existing test runner.
6. Use `docs/TD5_Center_Isolation.md` for the two-center demonstration. Keep TD-5 pending until real database acceptance passes.

The signed-in application now exposes billing, class availability and enrollment on port 5000. Center selection comes from the server-resolved staff session. Another center's IDs return Not found; attempts do not modify its records. No new database migration or Python dependency is required.

This package supplies application scoping for the routes currently implemented. Future feature cards must use the same hook/repository pattern and add isolation tests. It does not claim every future feature or TD-22 permission rule is already implemented.
