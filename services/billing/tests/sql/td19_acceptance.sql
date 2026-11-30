-- =====================================================================
-- TD-19 acceptance tests (FR-11, EX-5.1, TC-5.2). Run after the Billing migrations:
--   psql "$DATABASE_URL" -P pager=off -v ON_ERROR_STOP=1 -f tests/sql/td19_acceptance.sql
-- The restart and double-click cases with real commits are in tests/test_payment_replay.py.
-- Runs in a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got TEXT, want TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want; END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;

INSERT INTO billing_enrollments (id, center_id, family_id, student_id, tuition_currency, tuition_amount) VALUES
  ('0000000a-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000501','USD',100),
  ('0000000b-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000f01','0000000b-0000-0000-0000-000000000501','USD',100);
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"60","currency":"USD","due_date":"2026-10-10"},{"amount":"40","currency":"USD","due_date":"2026-10-25"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"100","currency":"USD","due_date":"2026-10-10"}]');

CREATE TEMP TABLE r (k TEXT PRIMARY KEY, v JSONB);
CREATE FUNCTION pg_temp.form(amount TEXT) RETURNS JSONB LANGUAGE sql AS $$
    SELECT jsonb_build_object('family_id','0000000a-0000-0000-0000-000000000f01','amount',amount,'currency','USD',
        'channel','whish','received_on','2026-10-10','allocations', jsonb_build_array(jsonb_build_object(
        'installment_id', (SELECT installment_id FROM installment_balances
                            WHERE family_id='0000000a-0000-0000-0000-000000000f01' AND seq_no=1), 'amount', amount)));
$$;

-- First save of submission S
INSERT INTO r SELECT 'first', record_payment('00000000-0000-0000-0000-00000000000a',
    '0000000a-0000-0000-0000-00000000aa19', pg_temp.form('30'), 'maya');
SELECT pg_temp.expect_eq('First save creates the payment', (SELECT v->>'created' FROM r WHERE k='first'), 'true');

-- =====================================================================
-- TC-5.2  The reply was lost; the same submission id is sent again:
--         one payment remains and the ORIGINAL result is returned
-- =====================================================================
INSERT INTO r SELECT 'retry', record_payment('00000000-0000-0000-0000-00000000000a',
    '0000000a-0000-0000-0000-00000000aa19', pg_temp.form('30'), 'maya');
SELECT pg_temp.expect_eq('TC-5.2 retry creates nothing', (SELECT v->>'created' FROM r WHERE k='retry'), 'false');
SELECT pg_temp.expect_eq('TC-5.2 one payment remains', (SELECT count(*)::text FROM payments), '1');
SELECT pg_temp.expect_eq('TC-5.2 the original receipt is returned',
    (SELECT v->'payment'->>'id' FROM r WHERE k='retry'), (SELECT v->'payment'->>'id' FROM r WHERE k='first'));
SELECT pg_temp.expect_eq('TC-5.2 balance counted once (USD 60 - 30)',
    (SELECT remaining::text FROM installment_balances WHERE family_id='0000000a-0000-0000-0000-000000000f01' AND seq_no=1), '30');

-- A repeat with DIFFERENT contents still returns the original and changes nothing:
-- a submission id names one save, whatever a retry sends.
INSERT INTO r SELECT 'changed', record_payment('00000000-0000-0000-0000-00000000000a',
    '0000000a-0000-0000-0000-00000000aa19', pg_temp.form('10'), 'maya');
SELECT pg_temp.expect_eq('Repeat with other contents returns the original amount',
    (SELECT v->'payment'->>'amount' FROM r WHERE k='changed'), '30');
SELECT pg_temp.expect_eq('Repeat with other contents creates nothing', (SELECT count(*)::text FROM payments), '1');

-- A repeat of an INVALID form whose id was never saved is still validated normally
DO $$
BEGIN
    PERFORM record_payment('00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-00000000bb19',
                           pg_temp.form('-5'), 'maya');
    RAISE EXCEPTION 'FAIL  invalid new submission was accepted';
EXCEPTION WHEN invalid_parameter_value THEN
    RAISE NOTICE 'PASS  a new submission id is still fully validated';
END $$;

-- NF-1: the same submission id in another center is a different save, and
-- never reveals Center A's payment
INSERT INTO r SELECT 'otherCenter', record_payment('00000000-0000-0000-0000-00000000000b',
    '0000000a-0000-0000-0000-00000000aa19',
    jsonb_build_object('family_id','0000000b-0000-0000-0000-000000000f01','amount','25','currency','USD',
        'channel','cash','received_on','2026-10-10','allocations', jsonb_build_array(jsonb_build_object(
        'installment_id', (SELECT installment_id FROM installment_balances WHERE family_id='0000000b-0000-0000-0000-000000000f01'),
        'amount','25'))), 'karim');
SELECT pg_temp.expect_eq('NF-1 same id in another center is its own payment',
    (SELECT (v->>'created') || ' ' || (v->'payment'->>'amount') FROM r WHERE k='otherCenter'), 'true 25');

DO $$ BEGIN RAISE NOTICE '=== ALL TD-19 TESTS PASSED ==='; END $$;
ROLLBACK;
