# TD-17 — Recover lost class and enrollment save replies

Owner: Christy. Traces: EX-1.3, EX-2.3, NF-2. Acceptance: TC-1.4 and TC-2.4.

Apply migration 009 with `python scripts/db_migrate.py` before starting the updated app. Migration 008 belongs to TD-16. Earlier applied migrations are unchanged.

## Behavior

The class and enrollment forms generate a submission UUID. Before sending a save, the browser persists only that UUID, scoped to the current center, staff account and form type. Names, parent contact details, fee values and CSRF tokens are not stored.

A successful reply shows Saved with a link to the persisted record. A lost reply, server error or unexpected login response shows Unconfirmed and disables Save. Staff can select Check save status. When reconnecting or reopening the same form after a browser/app restart, the pending ID is restored and automatically reconciled.

- Saved: show the existing record and keep Save disabled.
- Still running or database unavailable: remain Unconfirmed. Do not allow a retry.
- Confirmed absent: permit a manual retry with the same submission ID. After a browser restart the user may need to reenter form values, since personal form data is not persisted in browser storage.
- Confirmed validation rejection: show the named problem and allow correction with the same ID.

Both save wrappers and reconciliation use the same PostgreSQL transaction advisory lock, keyed by center, record type and submission ID. Reconciliation never interprets an active uncommitted save as an absent record. Existing records are returned before capacity validation, so a successful enrollment that took the last place remains recoverable. Class creation and generated occurrences commit together. An existing saved class does not generate duplicate occurrences on retry.

`GET /api/submissions/class/<submission-id>` requires Owner/Manager. Enrollment reconciliation requires Owner/Manager or Attendance staff. The center comes from the signed-in server session. A different center sees the same absent response as an unknown submission ID and no record contents.

## Tests

The workflow **TD-16 and TD-17 sprint tests** runs on push/PR with a disposable PostgreSQL 16 service. It includes real PostgreSQL restart/recovery, active-transaction and simultaneous-retry tests, Flask route tests, Node recovery-state tests and both SQL acceptance scripts. No Docker installation is needed on a teammate's laptop.

Local commands with a disposable PostgreSQL database:

```bash
python scripts/db_migrate.py
python -m pytest tests/test_makeups.py tests/test_makeup_postgres.py tests/test_recovery.py tests/test_recovery_postgres.py -v
node --test tests/test_save_recovery.js
```

Local verification before GitHub: five JavaScript tests and eight TD-17 Flask tests passed. PostgreSQL 16.2 standalone execution passed td17_acceptance.sql, covering both saved and absent class reconciliation, recovered enrollment replay at full capacity, exact-once linked records and center isolation. Networked integration/concurrency tests require the GitHub run, because this workspace blocks database server sockets.

Compatibility uses existing TD-6/TD-9 form URLs and retains ordinary HTML redirects for non-async clients. JavaScript is required for the Unconfirmed/reconciliation interface. Earlier SQL functions are retained for previous acceptance scripts, while the main app uses the new TD-17 wrappers.
