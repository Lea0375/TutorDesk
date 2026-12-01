-- =====================================================================
-- Family balances list (FR-12, A3). Run after the Billing migrations:
--   psql "$DATABASE_URL" -P pager=off -v ON_ERROR_STOP=1 -f tests/sql/family_balances_acceptance.sql
-- Runs in a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got TEXT, want TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want; END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;
CREATE FUNCTION pg_temp.fam(on_day DATE, fam TEXT) RETURNS JSONB LANGUAGE sql AS $$
    SELECT f -> 'currencies' FROM jsonb_array_elements(
        family_balances('00000000-0000-0000-0000-00000000000a', on_day) -> 'families') f WHERE f->>'family_id' = fam;
$$;

INSERT INTO billing_enrollments (id, center_id, family_id, student_id, tuition_currency, tuition_amount) VALUES
  ('0000000a-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000501','USD',100),
  ('0000000a-0000-0000-0000-000000000e02','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000502','LBP',1000000),
  ('0000000b-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000f01','0000000b-0000-0000-0000-000000000501','USD',100);
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"60","currency":"USD","due_date":"2026-10-10"},{"amount":"40","currency":"USD","due_date":"2026-10-25"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e02','LBP','1000000','2026-10-01','2026-10-31',
  '[{"amount":"1000000","currency":"LBP","due_date":"2026-10-20"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"100","currency":"USD","due_date":"2026-10-01"}]');
SELECT record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
  jsonb_build_object('family_id','0000000a-0000-0000-0000-000000000f01','amount','30','currency','USD','channel','whish',
    'received_on','2026-10-10','allocations', jsonb_build_array(jsonb_build_object('installment_id',
      (SELECT installment_id FROM installment_balances WHERE enrollment_id='0000000a-0000-0000-0000-000000000e01' AND seq_no=1),
      'amount','30'))), 'maya');

SELECT pg_temp.expect_eq('TC-6.1 on 11 Oct: USD 70 owed, USD 30 overdue',
  (pg_temp.fam('2026-10-11','0000000a-0000-0000-0000-000000000f01') -> 'USD')::text, '{"overdue": "30", "outstanding": "70"}');
SELECT pg_temp.expect_eq('LBP kept separately, not yet overdue on 11 Oct',
  (pg_temp.fam('2026-10-11','0000000a-0000-0000-0000-000000000f01') -> 'LBP')::text, '{"overdue": "0", "outstanding": "1000000"}');
SELECT pg_temp.expect_eq('Before anything is due (9 Oct): owed in full, nothing overdue',
  (pg_temp.fam('2026-10-09','0000000a-0000-0000-0000-000000000f01') -> 'USD')::text, '{"overdue": "0", "outstanding": "100"}');
SELECT pg_temp.expect_eq('NF-1 only Center A families are listed',
  (SELECT string_agg(f->>'family_id', ',') FROM jsonb_array_elements(
     family_balances('00000000-0000-0000-0000-00000000000a','2026-10-11') -> 'families') f),
  '0000000a-0000-0000-0000-000000000f01');
SELECT pg_temp.expect_eq('A center with nothing billed gets an empty list',
  (family_balances('00000000-0000-0000-0000-00000000000c','2026-10-11') -> 'families')::text, '[]');

DO $$ BEGIN RAISE NOTICE '=== ALL FAMILY BALANCES TESTS PASSED ==='; END $$;
ROLLBACK;
