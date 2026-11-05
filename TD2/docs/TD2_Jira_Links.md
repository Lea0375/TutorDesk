# TD-2 — Jira references and completion

## Ralph's actions

1. Review the four proposed rules in [TD2_rules.md](decisions/TD2_rules.md). Confirm them with the client where needed; change any rule the client disagrees with.
2. Record actual approval and date, then commit/push the approved document.
3. Open that file on GitHub. Copy its **real GitHub URL** and add it to TD-2 as a web link or in its description.
4. For each dependent card below, add the corresponding reference to its description. Open the relevant A1/A2/A3/A4 heading on GitHub and copy its section link. Replace the placeholder; a bare “A1” without a working document link is not the finished reference.

Paste pattern:

`Decision followed: TD-2 / A1 — <paste the actual GitHub section URL here>`

For multiple decisions, add one line per decision. A pinned commit/permalink records the approved version; if rules change later, update the card's link to the new approved revision. Do not invent a repository URL.

## Dependent-card mapping

| Jira card | Decision references | Reason |
| --- | --- | --- |
| TD-3 — Data model | A1, A2, A3 | Makeup states/links; exact money; center timezone and balances. |
| TD-6 — Class setup | A1 | Subject/level/track and destination schedule support compatibility. |
| TD-8 — Availability | A1 | Only booked makeups reserve destination seats. |
| TD-9 — Enrollment | A2 | Agreed fee and currency validation. |
| TD-10 — Capacity guards | A1 | Reservations, cancellation and atomic reschedule capacity. |
| TD-11 — Tuition plans | A2, A3 | Exact installments/currency and calendar due dates. |
| TD-13 — Family profile | A4 | Contact and language needed for notice review/sending. |
| TD-14 — Attendance | A1 | Only explicitly Absent lessons qualify. |
| TD-15 — Attendance history | A1 | Display linked makeup state and consumed entitlement. |
| TD-16 — Makeups | A1 | Full booking/reschedule/cancel policy. |
| TD-18 — Payments | A2 | Exact values and same-currency allocation limits. |
| TD-19 — Duplicate payments | A2 | Retry preserves the original exact amount/currency. |
| TD-20 — Overdue balances | A2, A3 | Exact remaining balances and Beirut date boundary. |
| TD-21 — Statements | A2, A3 | Separate currency totals and consistent overdue amounts. |
| TD-24 — Overdue families | A2, A3 | Same balance and overdue calculation. |
| TD-25 — Paid-plan lock | A2 | Do not overwrite plans with allocated payments. |
| TD-26 — Money tests | A2 | Precision, rejection and no-conversion examples. |
| TD-28 — Multilingual statements | A2, A3 | Same monetary/overdue values in every language. |
| TD-29 — Parent notices | A2, A3, A4 | Correct amounts/dates and explicit notice workflow. |
| TD-33 — End-to-end tests | A1, A2, A3, A4 | Validate the combined rules through the complete scenario. |
| TD-36 — Messaging stretch | A4 | Provider delivery state stays separate from manual Sent. |

Section links in this repository:

- [A1 — Makeups](decisions/TD2_rules.md#a1)
- [A2 — Money](decisions/TD2_rules.md#a2)
- [A3 — Overdue](decisions/TD2_rules.md#a3)
- [A4 — Notices](decisions/TD2_rules.md#a4)

## Completion evidence for TD-2

| Evidence | Current status |
| --- | --- |
| Four written policies | Prepared as proposals in this package. |
| Ralph's actual approval/date | Pending. |
| Approved document's GitHub link on TD-2 | Pending upload and link. |
| References added to every dependent Jira card | Mapping prepared; actual Jira edits pending. |

No Jira card has been edited by creating this package. TD-2 becomes Done after the approval and real links above are recorded. This is a decision/documentation task; Docker is not needed to approve or link it. The dependent implementation cards must still test their behavior against the approved rules.
