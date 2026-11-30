# For Ralph: plugging the TD-39 family dashboard into TD-38

The dashboard is built and tested (`tutordesk_app/family_portal.py`), but it is **not switched on**: it needs your TD-38 family sign-in. Nothing in the running app changes until you do the steps below.

## What TD-39 expects from TD-38

1. **Who the family is.** For a valid family session, a `before_request` hook sets:

   ```python
   g.family = {'family_id': <UUID>, 'center_id': <UUID>, 'parent_name': <str>}
   ```

   Resolve both IDs from the saved family account on the server, never from the browser. Leave `g.family` unset (or `None`) when there is no valid family session.

2. **Switch the dashboard on** in `create_app`, after your family auth is set up:

   ```python
   from .family_portal import init_family_portal
   init_family_portal(app)
   ```

3. **After a successful family sign-in**, redirect to `url_for('family_portal.dashboard')` (the URL is `/family/`).

4. **Optional endpoint names** the dashboard uses if they exist:
   - `family_auth.login`: a family with no session is redirected here (otherwise 401).
   - `family_auth.logout`: shows a Sign out button (POST with the `csrf` token).

5. **Your TD-5 endpoint test.** `tests/test_center_scope.py::test_all_business_endpoints_register_the_center_scope_hook` only allows staff-guarded endpoints. Add the family endpoints to its `reviewed` set:
   `'family_portal.dashboard'`, `'family_portal.child'`, `'family_portal.enrollment'` (plus your own family sign-in endpoints). They have their own guard (`signed_in_family`), which requires `g.family`.

## What TD-39 already covers (tests/test_family_portal.py, test_family_portal_postgres.py)

- Only that family's children and confirmed classes (name, day, time). Withdrawn enrollments are hidden.
- Clear empty states: no children, or a child with no classes.
- Another family's student or enrollment ID, in the same center or another one: 404 with no contents.
- Read-only: only GET routes; POST/PUT/PATCH/DELETE return 405.
- A family session cannot open staff pages (they redirect to staff sign-in); a staff session alone cannot open `/family/`.
- After sign-out (family session cleared), `/family/` is closed.
- Arabic is right-to-left; text is in the three language files.

The tests use a small stand-in for your family session that follows point 1 exactly. Once TD-38 exists, a test with your real sign-in is the last check.
