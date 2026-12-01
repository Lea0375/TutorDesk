-- =====================================================================
-- TutorDesk Billing — TD-24: Overdue families list and family balance details
-- Traces to: FR-14, NF-7, EX-6.1 (TC-6.1, TC-6.2)
--
-- overdue_families(center, as_of) lists every family of the center that has
-- at least one overdue installment, using TD-20's rule (remaining > 0 and due
-- date before the center's Beirut date). Per family it gives, PER CURRENCY,
-- the overdue and outstanding totals (never added or converted), how many
-- installments are overdue and the oldest overdue due date. Oldest first, so
-- the family that has waited longest is at the top.
--
-- Nothing is stored or cached: every call recomputes from installments and
-- payments, so a payment shows up on the very next refresh (NF-7).
-- Family names live in the Academic service; the web app shows them next to
-- these family ids. Details of one family: family_balance() from TD-20.
-- =====================================================================

-- Every installment of a center as of a date (same rule as TD-20's
-- installment_status, for all families at once).
CREATE FUNCTION center_installment_status(p_center_id UUID, p_as_of DATE DEFAULT NULL)
RETURNS TABLE (installment_id UUID, family_id UUID, currency currency_code,
               due_date DATE, remaining NUMERIC, is_overdue BOOLEAN)
LANGUAGE sql STABLE AS $$
    SELECT i.id, e.family_id, i.currency, i.due_date,
           i.amount - coalesce(paid.total, 0),
           (i.amount - coalesce(paid.total, 0) > 0 AND i.due_date < d.as_of)
      FROM (SELECT coalesce(p_as_of, center_today(p_center_id)) AS as_of) d
      JOIN installments i         ON i.center_id = p_center_id
      JOIN tuition_plans p        ON p.id = i.tuition_plan_id
      JOIN billing_enrollments e  ON e.id = p.enrollment_id
      LEFT JOIN LATERAL (
            SELECT sum(a.amount) AS total
              FROM payment_allocations a
              JOIN payments pay ON pay.id = a.payment_id
             WHERE a.installment_id = i.id AND pay.received_on <= d.as_of) paid ON TRUE;
$$;

CREATE FUNCTION overdue_families(p_center_id UUID, p_as_of DATE DEFAULT NULL)
RETURNS JSONB LANGUAGE sql STABLE AS $$
    WITH s AS (SELECT * FROM center_installment_status(p_center_id, p_as_of)),
    per_currency AS (
        SELECT family_id, currency,
               coalesce(sum(remaining) FILTER (WHERE is_overdue), 0) AS overdue,
               sum(remaining)                                         AS outstanding
          FROM s GROUP BY family_id, currency),
    fam AS (
        SELECT s.family_id,
               count(*) FILTER (WHERE s.is_overdue) AS overdue_installments,
               min(s.due_date) FILTER (WHERE s.is_overdue) AS oldest_overdue_due_date
          FROM s GROUP BY s.family_id
        HAVING bool_or(s.is_overdue))
    SELECT jsonb_build_object(
        'as_of', coalesce(p_as_of, center_today(p_center_id)),
        'families', coalesce((
            SELECT jsonb_agg(jsonb_build_object(
                       'family_id', f.family_id,
                       'overdue_installments', f.overdue_installments,
                       'oldest_overdue_due_date', f.oldest_overdue_due_date,
                       'overdue', (SELECT jsonb_object_agg(c.currency, c.overdue::text)
                                     FROM per_currency c WHERE c.family_id = f.family_id AND c.overdue > 0),
                       'outstanding', (SELECT jsonb_object_agg(c.currency, c.outstanding::text)
                                         FROM per_currency c WHERE c.family_id = f.family_id AND c.outstanding > 0))
                   ORDER BY f.oldest_overdue_due_date, f.family_id)
              FROM fam f), '[]'::jsonb),
        'message', CASE WHEN EXISTS (SELECT 1 FROM fam) THEN NULL ELSE 'No overdue balances' END);
$$;
