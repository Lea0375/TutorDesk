-- =====================================================================
-- TutorDesk Billing — TD-20: Installment balance and overdue rule (Beirut date)
-- Traces to: FR-12, A3 (TC-6.1, TC-6.2)
--
--   remaining = installment amount − payments allocated to it
--   overdue   = remaining > 0  AND  due date is BEFORE the center's date
--
-- "The center's date" is the calendar date in Asia/Beirut (A3), not the
-- server's (UTC) date: at 01:30 in Beirut it is already the next day while
-- UTC still shows the previous one. An installment due today is not overdue.
--
-- family_balance(center, family, as_of) answers "what does this family owe,
-- and what is overdue, as of this date?" Totals are kept PER CURRENCY and are
-- never added together or converted (EX-6.2, A2).
-- =====================================================================

-- The center's calendar date at a given moment (A3: Asia/Beirut, one place to change it)
CREATE FUNCTION center_date_at(p_center_id UUID, p_at TIMESTAMPTZ) RETURNS DATE
LANGUAGE sql STABLE AS $$
    SELECT (p_at AT TIME ZONE 'Asia/Beirut')::date;
$$;

CREATE OR REPLACE FUNCTION center_today(p_center UUID) RETURNS DATE
LANGUAGE sql STABLE AS $$
    SELECT center_date_at(p_center, now());
$$;

-- Each installment of a family as of a date. Only payments RECEIVED on or before
-- that date count, so a past date shows what was true on that day.
CREATE FUNCTION installment_status(p_center_id UUID, p_family_id UUID, p_as_of DATE DEFAULT NULL)
RETURNS TABLE (installment_id UUID, enrollment_id UUID, student_id UUID, seq_no SMALLINT,
               currency currency_code, amount NUMERIC, due_date DATE,
               allocated NUMERIC, remaining NUMERIC, is_overdue BOOLEAN)
LANGUAGE sql STABLE AS $$
    SELECT i.id, e.id, e.student_id, i.seq_no, i.currency, i.amount, i.due_date,
           coalesce(paid.total, 0),
           i.amount - coalesce(paid.total, 0),
           (i.amount - coalesce(paid.total, 0) > 0 AND i.due_date < d.as_of)
      FROM (SELECT coalesce(p_as_of, center_today(p_center_id)) AS as_of) d
      JOIN installments i         ON i.center_id = p_center_id
      JOIN tuition_plans p        ON p.id = i.tuition_plan_id
      JOIN billing_enrollments e  ON e.id = p.enrollment_id AND e.family_id = p_family_id
      LEFT JOIN LATERAL (
            SELECT sum(a.amount) AS total
              FROM payment_allocations a
              JOIN payments pay ON pay.id = a.payment_id
             WHERE a.installment_id = i.id AND pay.received_on <= d.as_of) paid ON TRUE
     ORDER BY i.due_date, e.id, i.seq_no;
$$;

-- A family's balance: per-currency totals plus every installment.
CREATE FUNCTION family_balance(p_center_id UUID, p_family_id UUID, p_as_of DATE DEFAULT NULL)
RETURNS JSONB LANGUAGE sql STABLE AS $$
    WITH s AS (SELECT * FROM installment_status(p_center_id, p_family_id, p_as_of))
    SELECT jsonb_build_object(
        'family_id', p_family_id,
        'as_of', coalesce(p_as_of, center_today(p_center_id)),
        'currencies', coalesce((
            SELECT jsonb_object_agg(currency, jsonb_build_object(
                       'outstanding', outstanding::text, 'overdue', overdue::text))
              FROM (SELECT currency,
                           sum(remaining) AS outstanding,
                           coalesce(sum(remaining) FILTER (WHERE is_overdue), 0) AS overdue
                      FROM s GROUP BY currency) t), '{}'::jsonb),
        'installments', coalesce((
            SELECT jsonb_agg(jsonb_build_object(
                       'installment_id', installment_id, 'enrollment_id', enrollment_id,
                       'student_id', student_id, 'seq_no', seq_no, 'currency', currency,
                       'amount', amount::text, 'due_date', due_date,
                       'allocated', allocated::text, 'remaining', remaining::text,
                       'is_overdue', is_overdue) ORDER BY due_date, seq_no)
              FROM s), '[]'::jsonb));
$$;
