-- =====================================================================
-- TD-20 acceptance tests (FR-12, A3, TC-6.1, TC-6.2). Run after the Billing migrations:
--   psql "$DATABASE_URL" -P pager=off -v ON_ERROR_STOP=1 -f tests/sql/td20_acceptance.sql
-- Runs in a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got TEXT, want TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want; END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;

-- Shorthands: totals for family F of Center A on a given date
CREATE FUNCTION pg_temp.bal(fam TEXT, cur TEXT, what TEXT, on_day DATE) RETURNS TEXT LANGUAGE sql AS $$
    SELECT family_balance('00000000-0000-0000-0000-00000000000a', fam::uuid, on_day) -> 'currencies' -> cur ->> what;
$$;

INSERT INTO billing_enrollments (id, center_id, family_id, student_id, tuition_currency, tuition_amount) VALUES
  -- Family F: the spec's example (USD 100 = 60 due 10 Oct + 40 due 25 Oct)
  ('0000000a-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000501','USD',100),
  -- Family F also has an LBP enrollment (separate currency totals)
  ('0000000a-0000-0000-0000-000000000e02','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000502','LBP',1000000),
  -- Family G: nothing due before 11 Oct (TC-6.2)
  ('0000000a-0000-0000-0000-000000000e03','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f02','0000000a-0000-0000-0000-000000000503','USD',50),
  -- Family B in Center B
  ('0000000b-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000f01','0000000b-0000-0000-0000-000000000501','USD',100);

SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"60","currency":"USD","due_date":"2026-10-10"},{"amount":"40","currency":"USD","due_date":"2026-10-25"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e02','LBP','1000000','2026-10-01','2026-10-31',
  '[{"amount":"1000000","currency":"LBP","due_date":"2026-10-05"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e03','USD','50','2026-10-01','2026-10-31',
  '[{"amount":"20","currency":"USD","due_date":"2026-10-11"},{"amount":"30","currency":"USD","due_date":"2026-10-20"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"100","currency":"USD","due_date":"2026-10-01"}]');

-- USD 30 paid by Whish on 10 Oct, allocated to the USD 60 installment
SELECT record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
  jsonb_build_object('family_id','0000000a-0000-0000-0000-000000000f01','amount','30','currency','USD','channel','whish',
    'received_on','2026-10-10','allocations', jsonb_build_array(jsonb_build_object('installment_id',
      (SELECT installment_id FROM installment_balances WHERE enrollment_id='0000000a-0000-0000-0000-000000000e01' AND seq_no=1),
      'amount','30'))), 'maya');

-- =====================================================================
-- TC-6.1  Checked on 11 Oct: USD 30 overdue, USD 70 outstanding
-- =====================================================================
SELECT pg_temp.expect_eq('TC-6.1 USD outstanding on 11 Oct', pg_temp.bal('0000000a-0000-0000-0000-000000000f01','USD','outstanding','2026-10-11'), '70');
SELECT pg_temp.expect_eq('TC-6.1 USD overdue on 11 Oct (only the first installment)', pg_temp.bal('0000000a-0000-0000-0000-000000000f01','USD','overdue','2026-10-11'), '30');
SELECT pg_temp.expect_eq('TC-6.1 each installment: remaining / overdue',
  (SELECT string_agg(remaining::text || '/' || is_overdue, ', ' ORDER BY due_date)
     FROM installment_status('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','2026-10-11') WHERE currency='USD'),
  '30/true, 40/false');

-- =====================================================================
-- TC-6.2  All unpaid installments due today or later: nothing overdue
-- =====================================================================
SELECT pg_temp.expect_eq('TC-6.2 due TODAY is not overdue (11 Oct)', pg_temp.bal('0000000a-0000-0000-0000-000000000f02','USD','overdue','2026-10-11'), '0');
SELECT pg_temp.expect_eq('TC-6.2 still owed in full', pg_temp.bal('0000000a-0000-0000-0000-000000000f02','USD','outstanding','2026-10-11'), '50');
SELECT pg_temp.expect_eq('TC-6.2 overdue the day after its due date (12 Oct)', pg_temp.bal('0000000a-0000-0000-0000-000000000f02','USD','overdue','2026-10-12'), '20');
SELECT pg_temp.expect_eq('Spec example on its due date (10 Oct): not overdue yet', pg_temp.bal('0000000a-0000-0000-0000-000000000f01','USD','overdue','2026-10-10'), '0');

-- =====================================================================
-- Beirut date, not server (UTC) date (A3)
-- =====================================================================
SELECT pg_temp.expect_eq('Summer: 22:30 UTC on 10 Oct is already 11 Oct in Beirut',
  center_date_at('00000000-0000-0000-0000-00000000000a', '2026-10-10 22:30:00+00')::text, '2026-10-11');
SELECT pg_temp.expect_eq('Summer: 20:30 UTC on 10 Oct is still 10 Oct in Beirut',
  center_date_at('00000000-0000-0000-0000-00000000000a', '2026-10-10 20:30:00+00')::text, '2026-10-10');
SELECT pg_temp.expect_eq('Winter: 21:30 UTC on 10 Dec is still 10 Dec in Beirut',
  center_date_at('00000000-0000-0000-0000-00000000000a', '2026-12-10 21:30:00+00')::text, '2026-12-10');
SELECT pg_temp.expect_eq('Winter: 22:30 UTC on 10 Dec is already 11 Dec in Beirut',
  center_date_at('00000000-0000-0000-0000-00000000000a', '2026-12-10 22:30:00+00')::text, '2026-12-11');
SELECT pg_temp.expect_eq('Default date is today in Beirut',
  (family_balance('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01') ->> 'as_of'),
  center_date_at('00000000-0000-0000-0000-00000000000a', now())::text);

-- =====================================================================
-- Extra rules
-- =====================================================================
SELECT pg_temp.expect_eq('USD and LBP kept separate, never added (EX-6.2)',
  pg_temp.bal('0000000a-0000-0000-0000-000000000f01','LBP','outstanding','2026-10-11') || ' LBP / ' ||
  pg_temp.bal('0000000a-0000-0000-0000-000000000f01','USD','outstanding','2026-10-11') || ' USD', '1000000 LBP / 70 USD');
SELECT pg_temp.expect_eq('A payment received AFTER the date does not count on that date',
  (SELECT allocated::text FROM installment_status('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','2026-10-09')
    WHERE currency='USD' AND seq_no=1), '0');

-- Pay the rest of the first installment: a fully paid installment is never overdue
SELECT record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
  jsonb_build_object('family_id','0000000a-0000-0000-0000-000000000f01','amount','30','currency','USD','channel','cash',
    'received_on','2026-10-12','allocations', jsonb_build_array(jsonb_build_object('installment_id',
      (SELECT installment_id FROM installment_balances WHERE enrollment_id='0000000a-0000-0000-0000-000000000e01' AND seq_no=1),
      'amount','30'))), 'maya');
SELECT pg_temp.expect_eq('Fully paid past installment is not overdue (13 Oct)',
  pg_temp.bal('0000000a-0000-0000-0000-000000000f01','USD','overdue','2026-10-13'), '0');
SELECT pg_temp.expect_eq('...and USD 40 is still outstanding', pg_temp.bal('0000000a-0000-0000-0000-000000000f01','USD','outstanding','2026-10-13'), '40');
SELECT pg_temp.expect_eq('NF-1 Center B family is invisible from Center A',
  (family_balance('00000000-0000-0000-0000-00000000000a','0000000b-0000-0000-0000-000000000f01','2026-10-11') -> 'installments')::text, '[]');

DO $$ BEGIN RAISE NOTICE '=== ALL TD-20 TESTS PASSED ==='; END $$;
ROLLBACK;
