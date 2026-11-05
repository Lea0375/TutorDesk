# TD-2 — Product decisions A1–A4

**Owner:** Ralph, Product Owner · **Prepared:** 5 November 2026  
**Status of all four decisions:** Proposed; Ralph's approval pending.  
**Approved by / date:** Pending. Approval must be recorded before TD-2 is Done.

These rules define the planned semester prototype. They are proposed decisions, not claims of an interview or approval already received. After agreement, Ralph changes the status to **Approved**, records the actual approval date, and links this file on TD-2. Later changes require a dated revision and updates to the affected cards.

## A1

### Makeup booking, rescheduling and cancellation

| Situation | Decision |
| --- | --- |
| Eligibility | Only an explicitly recorded **Absent** lesson permits a makeup. Unmarked is not Absent. The makeup stays linked to that original absence and student. |
| Compatible destination | Same subject and level, compared after trimming/case normalization; same Bac track, or both tracks unset. Subject/level must be configured before booking. Choose a scheduled session that has not started. |
| States | `pending`: no reserved seat; `booked`: seat reserved at the destination; `completed`: makeup consumed; `cancelled`: reservation released. |
| Limit | At most one pending/booked makeup for an absence. A completed makeup consumes the entitlement: no second replacement for that absence. |
| Reschedule | Authorized staff may change a booked makeup before its current destination starts. Keep the same makeup record/absence link. Check destination compatibility and capacity and move the reservation in one transaction. If the move fails, keep the original booking and seat. |
| Cancel | Before the destination starts, authorized staff may cancel. Release its seat but retain the record and original absence. A replacement may subsequently be booked for that absence, subject to the same limit. |
| After session start | Routine cancellation/rescheduling is blocked. Once the session is held, close the booked makeup as completed, even if the student missed it. Exceptional corrections require an explicit later Product Owner decision; the app does not automatically grant another entitlement. |

**Check:** A full destination rejects a reschedule without losing the old booking. Cancelling a booked makeup frees exactly one destination seat. Pending does not consume capacity.

**Implementation:** TD-3/TD-10 already provide status/active-booking constraints and capacity protection. TD-16 must still implement compatibility, timing, consumed-entitlement checks and the reschedule/cancel flow. Those rules are not all enforced by the current schema alone.

## A2

### USD/LBP precision and no conversion

- Store and calculate money using exact decimals, never binary floating point.
- USD uses cent precision and displays two decimal places. LBP uses whole pounds and displays no decimals.
- Reject fractional cents/fractional LBP; never silently round. Reject nonpositive tuition/installment/payment inputs. A derived balance may be zero.
- No automatic exchange rate or USD↔LBP conversion. A payment allocation must match the installment's currency; tuition plans must match their enrollment's currency.
- Statements and totals show USD and LBP separately. Do not combine them into one monetary total.
- Allocations cannot exceed either the installment's outstanding amount or the payment's unallocated amount. A tuition plan with allocated payments cannot be overwritten.

**Check:** USD `10.505` and LBP `1000.5` are rejected. Exact USD `0.10 + 0.20 = 0.30`. LBP cannot settle a USD installment.

**Implementation:** These rules match the current TD-3 money/foreign-key/allocation guards; retain them in the forms and reports.

## A3

### Overdue date and timezone

- Use the center's configured timezone, **Asia/Beirut** for this project. Use the timezone name, not a fixed UTC offset or the staff device's date.
- A due date is a calendar date. The installment remains due throughout that day and becomes overdue at the beginning of the next Beirut day, if a positive balance remains.
- `remaining = installment amount − same-currency allocations`.
- `overdue = remaining > 0 AND due_date < current_center_date`.
- Calculate on a fresh read; do not store an overdue flag that becomes stale overnight. Unallocated payments do not reduce a particular installment's balance.

**Check:** An unpaid installment due 5 November is not overdue on 5 November in Beirut; it is overdue from 6 November. A fully allocated installment is never overdue.

**Implementation:** Matches TD-3's `installment_balances` view. TD-20 and all overdue reports must use that rule.

## A4

### Parent-notice status rules

| State / event | Decision |
| --- | --- |
| Draft | Message generated or edited; staff have not approved this version. |
| Reviewed | Authorized staff checked the recipient, language and content. Editing it returns it to Draft. |
| Copy/share/print | Does not automatically mark the notice Sent. |
| Sent | After actually sending through the external channel, staff explicitly mark the reviewed version Sent. Record staff member and timestamp. Repeating the action does not create another send record or change the original timestamp. |
| Missing contact/language | Draft can be saved, but review/sending is blocked until the family's contact and preferred language are provided. Do not silently choose a language. |
| After Sent | Preserve that version and its history. Corrections create a new Draft rather than rewriting the sent text. |
| Delivery proof | Manual Sent does not mean Delivered or Read. Real provider delivery results belong to optional TD-36 and must be recorded separately from the manual workflow. |

**Check:** Copying a Reviewed message leaves it Reviewed. Explicitly marking it Sent records one event. Editing a Reviewed message resets it to Draft.

**Implementation:** TD-29 still needs notice storage/status transitions; no notice table exists in the supplied TD-3 migration. Add a new migration rather than editing the applied TD-3 schema.
