# Sandro: TD-21, TD-28, TD-29 and TD-39 handoff

| Ticket | Sprint | Status after this upload |
| --- | --- | --- |
| TD-21 Fee statement with separate USD and LBP subtotals | 2 | **Live**: `/families/<id>/statement` |
| TD-28 Statements in Arabic, French and English, printable | 3 | **Live**: same page, in the family's language |
| TD-29 Parent notice: generate, review, copy or share, mark Sent | 3 | **Live** after the `029` migration runs: `/families/<id>/notices` |
| TD-39 Family dashboard | 2 | **Built and tested, not switched on**: needs Ralph's TD-38 sign-in (see `TD39_FOR_RALPH.md`) |

**No teammate's file is changed.** Every file is either new or one of Sandro's own TD-12/TD-13 files. The new pages switch on from Sandro's `family_routes.py`, and their links are on Sandro's family profile page.

## Files

**New**
- `tutordesk_app/statement.py`, `statement_store.py`, `statement_routes.py`, `templates/statement.html`, `templates/statement_unavailable.html`: TD-21/28
- `tutordesk_app/notices.py`, `notice_templates.py`, `notice_store.py`, `notice_routes.py`, `templates/notices.html`, `notice_review.html`, `notice_blocked.html`, `notice_detail.html`: TD-29
- `db/migrations/029_td29_parent_notices.sql`: TD-29 table. Status is only `draft` or `sent`; the database rejects anything else. Numbered 029 so it cannot collide with teammates' next numbers.
- `tutordesk_app/family_portal.py`, `templates/family_dashboard.html`, `family_child.html`, `_family_classes.html`: TD-39
- `tutordesk_app/static/td_print.js`: Print, Copy and Share buttons
- `tutordesk_app/translations/billing_en.py`, `billing_fr.py`, `billing_ar.py`: all new text, so the shared language files Michael also edits are untouched
- `tests/test_statement.py`, `test_statement_postgres.py`, `test_notices.py`, `test_notices_postgres.py`, `test_family_portal.py`, `test_family_portal_postgres.py`, `billing_fixtures.py`
- `.github/workflows/sandro-tests.yml`: runs these tests and the TD-12 translation check on every push

**Sandro's own files, updated**
- `tutordesk_app/family_routes.py` (TD-13): 2 lines at the end switch on the statement and notice pages
- `tutordesk_app/templates/family_profile.html` (TD-13): "Fee statement" and "Parent notices" links
- `tutordesk_app/templates/_family_styles.html` (TD-13): one style so class times stay on one line
- `tutordesk_app/translations/__init__.py` (TD-12): adds the billing text files to the catalogs
- `tests/test_translations.py` (TD-12): checks the billing files never repeat a shared key

## Acceptance criteria

| Ticket | Criterion | Proof |
| --- | --- | --- |
| TD-21 | TC-6.1: both installments and the payment with correct remaining | USD 60 → 30 remaining after the USD 30 Whish payment; USD 40 → 40. Tested in memory and on PostgreSQL. |
| TD-21 | TC-6.3: USD 20 + LBP 1,000,000 → separate subtotals, no converted total | One subtotal row per currency; no total that adds them; the page states amounts are never converted. |
| TD-28 | TN-5: all 3 languages, long names, mixed currencies → complete text, Arabic RTL, numbers unchanged | Rendered in AR/FR/EN with long French and Arabic names: every heading present, `dir="rtl"` for Arabic, identical numbers (`USD 20.00`, `LBP 1,000,000`, dates `dd/mm/yyyy`). Checked in Chrome on desktop, phone and print. |
| TD-28 | TC-6.4: data cannot load → Unavailable, no old statement | 503 "Statement unavailable" with no figures, including with the database unreachable; every statement response is `Cache-Control: no-store`. |
| TD-29 | French family with contact → French notice, correct amount, recipient shown | "USD 70.00 restant dû, dont USD 30.00 en retard" from the real TC-6.1 balances; name, phone and email shown before saving. |
| TD-29 | No contact or no language → blocked, field named (TC-7.2) | Checked when preparing and again when marking Sent. |
| TD-29 | Arabic template missing → blocked, no substitution (TC-7.3) | "The Arabic template for this notice is missing. Nothing was written in another language." Notice wording is kept apart from interface text, so there is no English fallback. |
| TD-29 | Only Draft or Sent; Delivered never appears | Database enum has only `draft`/`sent`; no "Delivered" in any language; Sent can be set once. |
| TD-39 | All five criteria | See `TD39_FOR_RALPH.md`. |

Also: every query is limited to the signed-in center; another center's family, statement or notice is Not found; CSRF on every form; statements are for Owner/Manager and Billing staff; fee notices for Owner/Manager and Billing staff; lesson reminders for Owner/Manager and Attendance staff.

## Validation performed

- **272 tests pass** on PostgreSQL 16 with migrations 001–009 plus 029: the team's 192 plus 80 new ones.
- **4 failures that were already there before these changes:** `tests/test_class_postgres.py::test_tc21_each_track_…` (Michael, TD-6) expects 2 places but gets 20. They fail the same way on the unchanged repository.
- Chrome check (desktop 1280 px and phone 390 px): statement in AR/FR/EN, notices, notice review, family profile, family dashboard. No clipped text, no sideways scroll; Arabic is right-to-left; printing hides the toolbar. A notice was saved and marked Sent in the browser.

## Decisions to confirm

- **Statement period:** chosen with From/To; the default runs from the 1st of last month to the end of next month. Unpaid installments from before the period appear as their own "Unpaid from before this period" figure per currency.
- **Statement language:** the family's preferred language. Staff can switch it for one view. With no preference saved, the interface language is used and the page says so.
- **Notices:** TutorDesk never sends messages itself. Staff copy, share (phone share sheet) or open their email app, then mark it Sent (TD-36 messaging integration stays a stretch goal).
- **Arabic and French wording** should be read by a native speaker before the demo.
