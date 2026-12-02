-- =====================================================================
-- TD-25 acceptance tests (FR-9, EX-4.3, A2, TC-4.4). Run after the Billing migrations:
--   psql "$DATABASE_URL" -P pager=off -v ON_ERROR_STOP=1 -f tests/sql/td25_acceptance.sql
-- Runs in a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got TEXT, want TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want; END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;
CREATE FUNCTION pg_temp.plan() RETURNS JSONB LANGUAGE sql AS $$
    SELECT enrollment_plans('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01') -> 'plans' -> 0;
$$;
CREATE FUNCTION pg_temp.shape() RETURNS TEXT LANGUAGE sql AS $$
    SELECT (pg_temp.plan()->>'agreed_amount') || ': ' || string_agg((i->>'amount') || ' due ' || (i->>'due_date') || ' paid ' || (i->>'allocated'), ', ' ORDER BY (i->>'seq_no')::int)
      FROM jsonb_array_elements(pg_temp.plan()->'installments') i;
$$;

INSERT INTO billing_enrollments (id, center_id, family_id, student_id, tuition_currency, tuition_amount) VALUES
  ('0000000a-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000501','USD',100);
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"60","currency":"USD","due_date":"2026-10-10"},{"amount":"40","currency":"USD","due_date":"2026-10-25"}]');

-- Before any payment the plan is open and may be changed (TC-4.1 still allowed)
SELECT pg_temp.expect_eq('Unpaid plan is not locked', pg_temp.plan()->>'locked', 'false');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"50","currency":"USD","due_date":"2026-10-10"},{"amount":"50","currency":"USD","due_date":"2026-10-25"}]');
SELECT pg_temp.expect_eq('Unpaid plan can be changed', pg_temp.shape(), '100: 50 due 2026-10-10 paid 0, 50 due 2026-10-25 paid 0');

-- USD 30 allocated to the first installment
SELECT record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
  jsonb_build_object('family_id','0000000a-0000-0000-0000-000000000f01','amount','30','currency','USD','channel','whish',
    'received_on','2026-10-10','reference','WH-1','allocations', jsonb_build_array(jsonb_build_object('installment_id',
      (SELECT installment_id FROM installment_balances WHERE enrollment_id='0000000a-0000-0000-0000-000000000e01' AND seq_no=1),
      'amount','30'))), 'maya');
SELECT pg_temp.expect_eq('Plan with USD 30 allocated is locked', pg_temp.plan()->>'locked', 'true');
SELECT pg_temp.expect_eq('EX-4.3 its existing allocation is shown (amount, date, channel, reference)',
  (SELECT (a->>'amount') || ' ' || (a->>'received_on') || ' ' || (a->>'channel') || ' ' || (a->>'reference')
     FROM jsonb_array_elements(pg_temp.plan()->'installments'->0->'allocations') a), '30 2026-10-10 whish WH-1');

-- =====================================================================
-- TC-4.4  Maya tries to change its installments: refused, plan and allocation unchanged
-- =====================================================================
DO $$
DECLARE det TEXT;
BEGIN
    PERFORM save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
      '[{"amount":"100","currency":"USD","due_date":"2026-10-10"}]');
    RAISE EXCEPTION 'FAIL  TC-4.4 a paid plan was overwritten';
EXCEPTION WHEN invalid_parameter_value THEN
    GET STACKED DIAGNOSTICS det = PG_EXCEPTION_DETAIL;
    IF det NOT LIKE '%plan_has_payments%' THEN RAISE EXCEPTION 'FAIL  TC-4.4 wrong refusal: %', det; END IF;
    RAISE NOTICE 'PASS  TC-4.4 change refused with code plan_has_payments';
END $$;
SELECT pg_temp.expect_eq('TC-4.4 plan unchanged', pg_temp.shape(), '100: 50 due 2026-10-10 paid 30, 50 due 2026-10-25 paid 0');
SELECT pg_temp.expect_eq('TC-4.4 allocation unchanged', (SELECT sum(amount)::text FROM payment_allocations), '30');

-- Bypassing the function is blocked too (database trigger, A2)
DO $$
BEGIN
    BEGIN
        UPDATE installments SET amount = 70 WHERE seq_no = 2;
        RAISE EXCEPTION 'FAIL  direct edit of a paid plan was allowed';
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE 'PASS  direct edit of an installment of a paid plan is blocked';
    END;
    BEGIN
        DELETE FROM tuition_plans;
        RAISE EXCEPTION 'FAIL  a paid plan was deleted';
    EXCEPTION WHEN check_violation OR foreign_key_violation THEN
        RAISE NOTICE 'PASS  a paid plan cannot be deleted';
    END;
END $$;
SELECT pg_temp.expect_eq('NF-1 another center sees no plans',
  (enrollment_plans('00000000-0000-0000-0000-00000000000b','0000000a-0000-0000-0000-000000000e01')->'plans')::text, '[]');

DO $$ BEGIN RAISE NOTICE '=== ALL TD-25 TESTS PASSED ==='; END $$;
ROLLBACK;
