-- =====================================================================
-- Fee statement data (FR-12, FR-13, A3). Run after the Billing migrations:
--   psql "$DATABASE_URL" -P pager=off -v ON_ERROR_STOP=1 -f tests/sql/family_statement_acceptance.sql
-- Runs in a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got TEXT, want TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want; END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;

-- Family F: USD 60 due 5 days ago + USD 40 due in 10 days, USD 30 paid by Whish on the first;
-- an older LBP installment due 40 days ago, unpaid. Dates relative to today, so "overdue" is real.
INSERT INTO billing_enrollments (id, center_id, family_id, student_id, tuition_currency, tuition_amount) VALUES
  ('0000000a-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000501','USD',100),
  ('0000000a-0000-0000-0000-000000000e02','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000501','LBP',1000000);
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01','USD','100',
  center_today(NULL) - 30, center_today(NULL) + 30,
  jsonb_build_array(jsonb_build_object('amount','60','currency','USD','due_date', center_today(NULL) - 5),
                    jsonb_build_object('amount','40','currency','USD','due_date', center_today(NULL) + 10)));
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e02','LBP','1000000',
  center_today(NULL) - 60, center_today(NULL) - 30,
  jsonb_build_array(jsonb_build_object('amount','1000000','currency','LBP','due_date', center_today(NULL) - 40)));
SELECT record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
  jsonb_build_object('family_id','0000000a-0000-0000-0000-000000000f01','amount','30','currency','USD','channel','whish',
    'reference','WH-7731','received_on', center_today(NULL) - 5, 'allocations', jsonb_build_array(jsonb_build_object(
      'installment_id', (SELECT installment_id FROM installment_balances WHERE enrollment_id='0000000a-0000-0000-0000-000000000e01' AND seq_no=1),
      'amount','30'))), 'maya');

CREATE TEMP TABLE st AS SELECT family_statement('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01',
  center_today(NULL) - 20, center_today(NULL) + 20) AS v;

SELECT pg_temp.expect_eq('TC-6.1 both USD installments in the period, with remaining',
  (SELECT string_agg(i->>'amount' || ' paid ' || (i->>'allocated') || ' left ' || (i->>'remaining') || ' overdue ' || (i->>'is_overdue'), ' | '
     ORDER BY i->>'due_date') FROM st, jsonb_array_elements(v->'installments') i),
  '60 paid 30 left 30 overdue true | 40 paid 0 left 40 overdue false');
SELECT pg_temp.expect_eq('The Whish payment is listed with its reference',
  (SELECT (a->>'amount') || ' ' || (a->>'channel') || ' ' || (a->>'reference') FROM st, jsonb_array_elements(v->'allocations') a),
  '30 whish WH-7731');
SELECT pg_temp.expect_eq('Older unpaid LBP shown apart, per currency, never converted',
  (SELECT (v->'earlier')::text FROM st), '[{"overdue": "1000000", "currency": "LBP", "remaining": "1000000"}]');
SELECT pg_temp.expect_eq('NF-1 another center sees an empty statement',
  (family_statement('00000000-0000-0000-0000-00000000000b','0000000a-0000-0000-0000-000000000f01',
     center_today(NULL) - 20, center_today(NULL) + 20) -> 'installments')::text, '[]');

DO $$ BEGIN RAISE NOTICE '=== ALL FAMILY STATEMENT TESTS PASSED ==='; END $$;
ROLLBACK;
