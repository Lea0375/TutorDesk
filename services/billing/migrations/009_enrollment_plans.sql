-- =====================================================================
-- TutorDesk Billing — TD-25: Lock tuition plans that already have payments
-- Traces to: FR-9, EX-4.3, A2 (TC-4.4)
--
-- Paid plans were already protected (TD-3 trigger guard_paid_plan, TD-11
-- save_tuition_plan refusing with code plan_has_payments). EX-4.3 also asks to
-- DISPLAY the existing allocation, so enrollment_plans(center, enrollment)
-- returns each plan of an enrollment with its installments, the payments
-- allocated to each one, and whether it is locked (any allocation at all).
-- =====================================================================

CREATE FUNCTION enrollment_plans(p_center_id UUID, p_enrollment_id UUID)
RETURNS JSONB LANGUAGE sql STABLE AS $$
    SELECT jsonb_build_object(
        'enrollment_id', p_enrollment_id,
        'plans', coalesce((
            SELECT jsonb_agg(jsonb_build_object(
                       'tuition_plan_id', p.id, 'currency', p.currency,
                       'agreed_amount', p.agreed_amount::text,
                       'period_start', p.period_start, 'period_end', p.period_end,
                       'locked', plan_has_allocations(p.id),
                       'installments', (
                           SELECT coalesce(jsonb_agg(jsonb_build_object(
                                      'installment_id', i.id, 'seq_no', i.seq_no, 'amount', i.amount::text,
                                      'due_date', i.due_date,
                                      'allocated', coalesce((SELECT sum(a.amount) FROM payment_allocations a
                                                             WHERE a.installment_id = i.id), 0)::text,
                                      'allocations', coalesce((
                                          SELECT jsonb_agg(jsonb_build_object(
                                                     'amount', a.amount::text, 'received_on', pay.received_on,
                                                     'channel', pay.channel, 'reference', pay.reference)
                                                 ORDER BY pay.received_on, a.id)
                                            FROM payment_allocations a JOIN payments pay ON pay.id = a.payment_id
                                           WHERE a.installment_id = i.id), '[]'::jsonb))
                                  ORDER BY i.seq_no), '[]'::jsonb)
                             FROM installments i WHERE i.tuition_plan_id = p.id))
                   ORDER BY p.period_start DESC)
              FROM tuition_plans p
             WHERE p.center_id = p_center_id AND p.enrollment_id = p_enrollment_id), '[]'::jsonb));
$$;
