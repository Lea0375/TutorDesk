-- =====================================================================
-- TD-18 acceptance tests (FR-10, UC-5). Run after the Billing migrations:
--   psql "$DATABASE_URL" -P pager=off -v ON_ERROR_STOP=1 -f tests/sql/td18_acceptance.sql
-- Runs in a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

CREATE FUNCTION pg_temp.expect_pay_error(label TEXT, form JSONB, want_field TEXT, want_code TEXT)
RETURNS JSONB LANGUAGE plpgsql AS $$
DECLARE msg TEXT; det TEXT; hit JSONB;
BEGIN
    BEGIN
        PERFORM record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(), form, 'tester');
    EXCEPTION WHEN others THEN
        GET STACKED DIAGNOSTICS msg = MESSAGE_TEXT, det = PG_EXCEPTION_DETAIL;
        IF msg <> 'payment_invalid' THEN RAISE EXCEPTION 'FAIL  %  — wrong error: %', label, msg; END IF;
        SELECT e INTO hit FROM jsonb_array_elements(det::jsonb) e
         WHERE e->>'field' = want_field AND e->>'code' = want_code;
        IF hit IS NULL THEN RAISE EXCEPTION 'FAIL  %  — expected % / %, got %', label, want_field, want_code, det; END IF;
        RAISE NOTICE 'PASS  %  (% → %)', label, want_field, hit->>'message';
        RETURN hit;
    END;
    RAISE EXCEPTION 'FAIL  %  — payment was recorded but should be rejected', label;
END $$;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got TEXT, want TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want; END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;

CREATE FUNCTION pg_temp.remaining(inst UUID) RETURNS TEXT LANGUAGE sql AS $$
    SELECT remaining::text FROM installment_balances WHERE installment_id = inst;
$$;
CREATE FUNCTION pg_temp.payment_count() RETURNS TEXT LANGUAGE sql AS $$
    SELECT count(*)::text FROM payments;
$$;

-- ---------------------------------------------------------------------
-- Fixtures: Center A, family F with a USD enrollment (60 + 40) and an LBP
-- enrollment; family G (same center); Center B
-- ---------------------------------------------------------------------
INSERT INTO billing_enrollments (id, center_id, family_id, student_id, tuition_currency, tuition_amount) VALUES
  ('0000000a-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000501','USD',100),
  ('0000000a-0000-0000-0000-000000000e02','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000502','LBP',9000000),
  ('0000000a-0000-0000-0000-000000000e03','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f02','0000000a-0000-0000-0000-000000000503','USD',50),
  ('0000000b-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000f01','0000000b-0000-0000-0000-000000000501','USD',100);

CREATE TEMP TABLE ids (k TEXT PRIMARY KEY, v UUID);
INSERT INTO ids SELECT 'planF', save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
  'USD','100','2026-10-01','2026-10-31',
  '[{"amount":"60","currency":"USD","due_date":"2026-10-10"},{"amount":"40","currency":"USD","due_date":"2026-10-25"}]');
INSERT INTO ids SELECT 'planL', save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e02',
  'LBP','9000000','2026-10-01','2026-10-31','[{"amount":"9000000","currency":"LBP","due_date":"2026-10-10"}]');
INSERT INTO ids SELECT 'planG', save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e03',
  'USD','50','2026-10-01','2026-10-31','[{"amount":"50","currency":"USD","due_date":"2026-10-10"}]');
INSERT INTO ids SELECT 'planB', save_tuition_plan('00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000e01',
  'USD','100','2026-10-01','2026-10-31','[{"amount":"100","currency":"USD","due_date":"2026-10-10"}]');
INSERT INTO ids SELECT 'usd60', id FROM installments WHERE tuition_plan_id = (SELECT v FROM ids WHERE k='planF') AND seq_no = 1;
INSERT INTO ids SELECT 'usd40', id FROM installments WHERE tuition_plan_id = (SELECT v FROM ids WHERE k='planF') AND seq_no = 2;
INSERT INTO ids SELECT 'lbp',   id FROM installments WHERE tuition_plan_id = (SELECT v FROM ids WHERE k='planL');
INSERT INTO ids SELECT 'g50',   id FROM installments WHERE tuition_plan_id = (SELECT v FROM ids WHERE k='planG');
INSERT INTO ids SELECT 'b100',  id FROM installments WHERE tuition_plan_id = (SELECT v FROM ids WHERE k='planB');
CREATE FUNCTION pg_temp.id(key TEXT) RETURNS TEXT LANGUAGE sql AS $$ SELECT v::text FROM ids WHERE k = key $$;

-- Builds a payment form for family F; tests change one thing
CREATE FUNCTION pg_temp.form(amount TEXT, currency TEXT, channel TEXT, inst TEXT, alloc TEXT)
RETURNS JSONB LANGUAGE sql AS $$
    SELECT jsonb_build_object('family_id','0000000a-0000-0000-0000-000000000f01','amount',amount,
        'currency',currency,'channel',channel,'received_on','2026-10-10','reference','WH-1001',
        'allocations', jsonb_build_array(jsonb_build_object('installment_id',inst,'amount',alloc)));
$$;

-- =====================================================================
-- TC-5.1  USD 30 by Whish on 10 Oct, allocated to the USD 60 installment:
--         one receipt keeps all fields, balance becomes USD 30
-- =====================================================================
DO $$
DECLARE r JSONB;
BEGIN
    r := record_payment('00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-00000000aa01',
                        pg_temp.form('30','USD','Whish', pg_temp.id('usd60'), '30'), 'maya');
    PERFORM pg_temp.expect_eq('TC-5.1 one payment recorded', pg_temp.payment_count(), '1');
    PERFORM pg_temp.expect_eq('TC-5.1 receipt keeps all fields',
        concat_ws(' | ', r->'payment'->>'family_id', r->'payment'->>'amount', r->'payment'->>'currency',
                  r->'payment'->>'channel', r->'payment'->>'received_on', r->'payment'->>'reference',
                  r->'payment'->>'recorded_by'),
        '0000000a-0000-0000-0000-000000000f01 | 30 | USD | whish | 2026-10-10 | WH-1001 | maya');
    PERFORM pg_temp.expect_eq('TC-5.1 receipt shows the allocation and what is left',
        (r->'allocations'->0->>'amount') || ' paid, ' || (r->'allocations'->0->>'installment_remaining') || ' left', '30 paid, 30 left');
    PERFORM pg_temp.expect_eq('TC-5.1 balance becomes USD 30', pg_temp.remaining(pg_temp.id('usd60')::uuid), '30');
END $$;

-- =====================================================================
-- TC-5.3  LBP payment allocated to a USD installment: blocked, no exchange rate
-- =====================================================================
SELECT pg_temp.expect_pay_error('TC-5.3 LBP payment on USD installment',
  pg_temp.form('1000000','LBP','cash', pg_temp.id('usd60'), '1000000'), 'allocations[0].installment_id', 'currency_mismatch');
SELECT pg_temp.expect_eq('TC-5.3 balance unchanged, no conversion', pg_temp.remaining(pg_temp.id('usd60')::uuid), '30');

-- =====================================================================
-- TC-5.4  USD 30 outstanding: negative amount, unsupported channel or
--         USD 40 allocation are rejected; balance stays USD 30
-- =====================================================================
SELECT pg_temp.expect_pay_error('TC-5.4 negative amount',
  pg_temp.form('-30','USD','cash', pg_temp.id('usd60'), '30'), 'amount', 'must_be_positive');
SELECT pg_temp.expect_pay_error('TC-5.4 unsupported channel (card)',
  pg_temp.form('30','USD','card', pg_temp.id('usd60'), '30'), 'channel', 'unsupported_channel');
DO $$
DECLARE e JSONB;
BEGIN
    e := pg_temp.expect_pay_error('TC-5.4 USD 40 allocation on USD 30 outstanding',
      pg_temp.form('40','USD','cash', pg_temp.id('usd60'), '40'), 'allocations[0].amount', 'exceeds_outstanding');
    PERFORM pg_temp.expect_eq('TC-5.4 outstanding amount shown', e->>'outstanding', '30');
END $$;
SELECT pg_temp.expect_eq('TC-5.4 balance stays USD 30', pg_temp.remaining(pg_temp.id('usd60')::uuid), '30');
SELECT pg_temp.expect_eq('TC-5.4 no payment created by rejected saves', pg_temp.payment_count(), '1');

-- =====================================================================
-- Extra rules
-- =====================================================================
SELECT pg_temp.expect_pay_error('USD amount with 3 decimals',
  pg_temp.form('10.505','USD','cash', pg_temp.id('usd60'), '10'), 'amount', 'too_many_decimals');
SELECT pg_temp.expect_pay_error('LBP amount with decimals',
  pg_temp.form('1000.5','LBP','omt', pg_temp.id('lbp'), '1000'), 'amount', 'too_many_decimals');
SELECT pg_temp.expect_pay_error('Allocations more than the payment',
  pg_temp.form('20','USD','cash', pg_temp.id('usd60'), '25'), 'allocations', 'exceeds_payment');
SELECT pg_temp.expect_pay_error('No allocation chosen',
  pg_temp.form('20','USD','cash', pg_temp.id('usd60'), '20') - 'allocations', 'allocations', 'required');
SELECT pg_temp.expect_pay_error('Received date in the future',
  pg_temp.form('20','USD','cash', pg_temp.id('usd60'), '20') || '{"received_on":"2099-01-01"}', 'received_on', 'in_future');
SELECT pg_temp.expect_pay_error('Installment of another family',
  pg_temp.form('20','USD','cash', pg_temp.id('g50'), '20'), 'allocations[0].installment_id', 'other_family');
SELECT pg_temp.expect_pay_error('NF-1 installment of another center',
  pg_temp.form('20','USD','cash', pg_temp.id('b100'), '20'), 'allocations[0].installment_id', 'not_found');
SELECT pg_temp.expect_pay_error('NF-1 family of another center',
  pg_temp.form('20','USD','cash', pg_temp.id('usd60'), '20') || '{"family_id":"0000000b-0000-0000-0000-000000000f01"}', 'family_id', 'not_found');
-- Same submission id again (TD-19 will make this return the original receipt instead)
DO $$
DECLARE det TEXT;
BEGIN
    PERFORM record_payment('00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-00000000aa01',
                           pg_temp.form('10','USD','cash', pg_temp.id('usd40'), '10'), 'maya');
    RAISE EXCEPTION 'FAIL  duplicate submission was recorded twice';
EXCEPTION WHEN invalid_parameter_value THEN
    GET STACKED DIAGNOSTICS det = PG_EXCEPTION_DETAIL;
    IF det NOT LIKE '%duplicate_submission%' THEN RAISE EXCEPTION 'FAIL  duplicate submission: %', det; END IF;
    RAISE NOTICE 'PASS  same submission id is never recorded twice';
END $$;

-- One payment split over two installments; LBP whole amounts work
DO $$
DECLARE r JSONB;
BEGIN
    r := record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
          jsonb_build_object('family_id','0000000a-0000-0000-0000-000000000f01','amount','50','currency','USD',
            'channel','cash','received_on','2026-10-20','allocations', jsonb_build_array(
              jsonb_build_object('installment_id', pg_temp.id('usd60'), 'amount','30'),
              jsonb_build_object('installment_id', pg_temp.id('usd40'), 'amount','20'))), 'maya');
    PERFORM pg_temp.expect_eq('Split payment: both installments updated',
        pg_temp.remaining(pg_temp.id('usd60')::uuid) || ' + ' || pg_temp.remaining(pg_temp.id('usd40')::uuid), '0 + 20');
    r := record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
          pg_temp.form('4500000','LBP','omt', pg_temp.id('lbp'), '4500000'), 'maya');
    PERFORM pg_temp.expect_eq('LBP payment by OMT', pg_temp.remaining(pg_temp.id('lbp')::uuid), '4500000');
END $$;

-- Several problems reported together
DO $$
DECLARE det TEXT;
BEGIN
    PERFORM record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
        '{"amount":"-1","channel":"card","allocations":[]}'::jsonb, 'maya');
    RAISE EXCEPTION 'FAIL  multiple errors — accepted';
EXCEPTION WHEN invalid_parameter_value THEN
    GET STACKED DIAGNOSTICS det = PG_EXCEPTION_DETAIL;
    IF jsonb_array_length(det::jsonb) < 5 THEN RAISE EXCEPTION 'FAIL  multiple errors — got %', det; END IF;
    RAISE NOTICE 'PASS  all problems reported at once (% errors)', jsonb_array_length(det::jsonb);
END $$;

DO $$ BEGIN RAISE NOTICE '=== ALL TD-18 TESTS PASSED ==='; END $$;
ROLLBACK;
