-- =====================================================================
-- TutorDesk Billing — Family fee statement data (website TD-21/TD-28 statements)
-- Traces to: FR-12, FR-13, A3, EX-6.2
--
-- family_statement(center, family, from, to) returns, as of today (Beirut):
--   installments  due in the period, with amount, paid, remaining, overdue
--   allocations   every payment applied to those installments (date, channel, reference)
--   earlier       PER CURRENCY, what is still unpaid from installments due before
--                 the period, and how much of it is overdue
-- Same figures as installment_status (TD-20), so the statement, the Billing page
-- and the Overdue page always agree. Amounts are never added across currencies.
-- =====================================================================

CREATE FUNCTION family_statement(p_center_id UUID, p_family_id UUID, p_from DATE, p_to DATE)
RETURNS JSONB LANGUAGE sql STABLE AS $$
    WITH s AS (SELECT * FROM installment_status(p_center_id, p_family_id, NULL)),
    period AS (SELECT * FROM s WHERE due_date BETWEEN p_from AND p_to)
    SELECT jsonb_build_object(
        'family_id', p_family_id,
        'as_of', center_today(p_center_id),
        'installments', coalesce((
            SELECT jsonb_agg(jsonb_build_object(
                       'installment_id', installment_id, 'enrollment_id', enrollment_id,
                       'student_id', student_id, 'seq_no', seq_no, 'currency', currency,
                       'amount', amount::text, 'due_date', due_date, 'allocated', allocated::text,
                       'remaining', remaining::text, 'is_overdue', is_overdue)
                   ORDER BY due_date, installment_id) FROM period), '[]'::jsonb),
        'allocations', coalesce((
            SELECT jsonb_agg(jsonb_build_object(
                       'installment_id', a.installment_id, 'currency', a.currency, 'amount', a.amount::text,
                       'received_on', p.received_on, 'channel', p.channel, 'reference', p.reference)
                   ORDER BY p.received_on, a.id)
              FROM payment_allocations a
              JOIN payments p ON p.id = a.payment_id AND p.center_id = p_center_id
             WHERE a.center_id = p_center_id
               AND a.installment_id IN (SELECT installment_id FROM period)), '[]'::jsonb),
        'earlier', coalesce((
            SELECT jsonb_agg(jsonb_build_object('currency', currency, 'remaining', remaining::text,
                                                'overdue', overdue::text) ORDER BY currency)
              FROM (SELECT currency, sum(remaining) AS remaining,
                           coalesce(sum(remaining) FILTER (WHERE is_overdue), 0) AS overdue
                      FROM s WHERE due_date < p_from AND remaining > 0
                     GROUP BY currency) e), '[]'::jsonb));
$$;
