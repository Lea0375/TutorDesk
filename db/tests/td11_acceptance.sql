-- =====================================================================
-- TD-11 acceptance tests (FR-8, FR-9, UC-4). Run after migrations 001 + 002:
--   psql ... -v ON_ERROR_STOP=1 -f /tests/td11_acceptance.sql
-- Runs in a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

-- Expect save_tuition_plan to refuse, with a given field + code in the errors.
-- Returns that error object so a test can check more (e.g. the difference).
CREATE FUNCTION pg_temp.expect_plan_error(label TEXT, call TEXT, want_field TEXT, want_code TEXT)
RETURNS JSONB LANGUAGE plpgsql AS $$
DECLARE
    msg TEXT; det TEXT; hit JSONB;
BEGIN
    BEGIN
        EXECUTE call;
    EXCEPTION WHEN others THEN
        GET STACKED DIAGNOSTICS msg = MESSAGE_TEXT, det = PG_EXCEPTION_DETAIL;
        IF msg <> 'tuition_plan_invalid' THEN
            RAISE EXCEPTION 'FAIL  %  — wrong error: %', label, msg;
        END IF;
        SELECT e INTO hit FROM jsonb_array_elements(det::jsonb) e
         WHERE e->>'field' = want_field AND e->>'code' = want_code;
        IF hit IS NULL THEN
            RAISE EXCEPTION 'FAIL  %  — expected % / %, got %', label, want_field, want_code, det;
        END IF;
        RAISE NOTICE 'PASS  %  (% → %)', label, want_field, hit->>'message';
        RETURN hit;
    END;
    RAISE EXCEPTION 'FAIL  %  — plan was saved but should be rejected', label;
END $$;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got TEXT, want TEXT) RETURNS VOID
LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN
        RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want;
    END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;

-- ---------------------------------------------------------------------
-- Fixtures: Center A with a USD 100 enrollment and an LBP enrollment; Center B
-- ---------------------------------------------------------------------
INSERT INTO centers (id, name) VALUES
  ('00000000-0000-0000-0000-00000000000a', 'Center A'),
  ('00000000-0000-0000-0000-00000000000b', 'Center B');
INSERT INTO families (id, center_id, parent_name) VALUES
  ('0000000a-0000-0000-0000-000000000f01', '00000000-0000-0000-0000-00000000000a', 'Nour');
INSERT INTO students (id, center_id, family_id, first_name, last_name) VALUES
  ('0000000a-0000-0000-0000-000000000501', '00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-000000000f01', 'Sara', 'K'),
  ('0000000a-0000-0000-0000-000000000502', '00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-000000000f01', 'Omar', 'K');
INSERT INTO classes (id, center_id, name, max_enrollment, weekday, start_time, end_time, start_date) VALUES
  ('0000000a-0000-0000-0000-000000000c01', '00000000-0000-0000-0000-00000000000a', 'Math GS', 20, 2, '16:00', '17:30', '2026-10-01');
INSERT INTO enrollments (id, center_id, class_id, student_id, tuition_currency, tuition_amount) VALUES
  ('0000000a-0000-0000-0000-000000000e01', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000c01', '0000000a-0000-0000-0000-000000000501', 'USD', 100),
  ('0000000a-0000-0000-0000-000000000e02', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000c01', '0000000a-0000-0000-0000-000000000502', 'LBP', 9000000);

-- =====================================================================
-- TC-4.1  USD 100 = USD 60 due 10 Oct + USD 40 due 25 Oct → stored, total 100
-- =====================================================================
SELECT save_tuition_plan(
  '00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-000000000e01',
  'USD', '100', '2026-10-01', '2026-10-31',
  '[{"amount":"60","currency":"USD","due_date":"2026-10-10"},
    {"amount":"40","currency":"USD","due_date":"2026-10-25"}]');

SELECT pg_temp.expect_eq('TC-4.1 two installments stored',
  (SELECT count(*)::text FROM installments i JOIN tuition_plans p ON p.id = i.tuition_plan_id
    WHERE p.enrollment_id = '0000000a-0000-0000-0000-000000000e01' AND p.period_start = '2026-10-01'), '2');
SELECT pg_temp.expect_eq('TC-4.1 total is USD 100',
  (SELECT sum(i.amount)::text FROM installments i JOIN tuition_plans p ON p.id = i.tuition_plan_id
    WHERE p.enrollment_id = '0000000a-0000-0000-0000-000000000e01' AND p.period_start = '2026-10-01'), '100');
SELECT pg_temp.expect_eq('TC-4.1 amounts, currency and dates kept',
  (SELECT string_agg(i.amount || ' ' || i.currency || ' ' || i.due_date, ' | ' ORDER BY i.seq_no)
     FROM installments i JOIN tuition_plans p ON p.id = i.tuition_plan_id
    WHERE p.enrollment_id = '0000000a-0000-0000-0000-000000000e01' AND p.period_start = '2026-10-01'),
  '60 USD 2026-10-10 | 40 USD 2026-10-25');

-- LBP plan with whole amounts also saves
SELECT save_tuition_plan(
  '00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-000000000e02',
  'LBP', '9000000', '2026-10-01', '2026-10-31',
  '[{"amount":"4500000","currency":"LBP","due_date":"2026-10-10"},
    {"amount":"4500000","currency":"LBP","due_date":"2026-10-25"}]');
DO $$ BEGIN RAISE NOTICE 'PASS  LBP plan (0 decimals) saved'; END $$;

-- =====================================================================
-- TC-4.2  Totals of 90 or 110 → rejected, USD 10 difference shown
-- =====================================================================
DO $$
DECLARE e JSONB;
BEGIN
    e := pg_temp.expect_plan_error('TC-4.2 installments total 90',
      $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
         'USD','100','2026-10-01','2026-10-31',
         '[{"amount":"60","currency":"USD","due_date":"2026-10-10"},{"amount":"30","currency":"USD","due_date":"2026-10-25"}]')$q$,
      'installments_total', 'total_mismatch');
    PERFORM pg_temp.expect_eq('TC-4.2 difference shown for 90', e->>'difference' || ' ' || (e->>'direction'), '10 short');

    e := pg_temp.expect_plan_error('TC-4.2 installments total 110',
      $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
         'USD','100','2026-10-01','2026-10-31',
         '[{"amount":"60","currency":"USD","due_date":"2026-10-10"},{"amount":"50","currency":"USD","due_date":"2026-10-25"}]')$q$,
      'installments_total', 'total_mismatch');
    PERFORM pg_temp.expect_eq('TC-4.2 difference shown for 110', e->>'difference' || ' ' || (e->>'direction'), '10 over');
END $$;

SELECT pg_temp.expect_eq('TC-4.2 rejected saves left the plan unchanged',
  (SELECT string_agg(i.amount::text, '+' ORDER BY i.seq_no) FROM installments i JOIN tuition_plans p ON p.id = i.tuition_plan_id
    WHERE p.enrollment_id = '0000000a-0000-0000-0000-000000000e01' AND p.period_start = '2026-10-01'), '60+40');

-- =====================================================================
-- TC-4.3  Zero amount / no due date / LBP installment → field rejected, nothing saved
--         (new period November, so "nothing saved" can be checked)
-- =====================================================================
SELECT pg_temp.expect_plan_error('TC-4.3 zero amount',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
     'USD','100','2026-11-01','2026-11-30',
     '[{"amount":"0","currency":"USD","due_date":"2026-11-10"},{"amount":"100","currency":"USD","due_date":"2026-11-25"}]')$q$,
  'installments[0].amount', 'must_be_positive');

SELECT pg_temp.expect_plan_error('TC-4.3 missing due date',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
     'USD','100','2026-11-01','2026-11-30',
     '[{"amount":"60","currency":"USD","due_date":"2026-11-10"},{"amount":"40","currency":"USD"}]')$q$,
  'installments[1].due_date', 'required');

SELECT pg_temp.expect_plan_error('TC-4.3 LBP installment in a USD plan',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
     'USD','100','2026-11-01','2026-11-30',
     '[{"amount":"60","currency":"USD","due_date":"2026-11-10"},{"amount":"40","currency":"LBP","due_date":"2026-11-25"}]')$q$,
  'installments[1].currency', 'currency_mismatch');

SELECT pg_temp.expect_eq('TC-4.3 nothing saved for November',
  (SELECT count(*)::text FROM tuition_plans
    WHERE enrollment_id = '0000000a-0000-0000-0000-000000000e01' AND period_start = '2026-11-01'), '0');

-- =====================================================================
-- Extra rules
-- =====================================================================
SELECT pg_temp.expect_plan_error('USD installment with 3 decimals',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
     'USD','100','2026-11-01','2026-11-30',
     '[{"amount":"33.333","currency":"USD","due_date":"2026-11-10"},{"amount":"66.667","currency":"USD","due_date":"2026-11-25"}]')$q$,
  'installments[0].amount', 'too_many_decimals');

SELECT pg_temp.expect_plan_error('LBP installment with decimals',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e02',
     'LBP','9000000','2026-11-01','2026-11-30',
     '[{"amount":"4500000.5","currency":"LBP","due_date":"2026-11-10"},{"amount":"4499999.5","currency":"LBP","due_date":"2026-11-25"}]')$q$,
  'installments[0].amount', 'too_many_decimals');

SELECT pg_temp.expect_plan_error('No installments',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
     'USD','100','2026-11-01','2026-11-30','[]')$q$,
  'installments', 'required');

SELECT pg_temp.expect_plan_error('Plan currency differs from enrollment',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
     'LBP','9000000','2026-11-01','2026-11-30',
     '[{"amount":"9000000","currency":"LBP","due_date":"2026-11-10"}]')$q$,
  'currency', 'differs_from_enrollment');

SELECT pg_temp.expect_plan_error('Invalid date (30 Feb)',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
     'USD','100','2026-11-01','2026-11-30',
     '[{"amount":"100","currency":"USD","due_date":"2026-02-30"}]')$q$,
  'installments[0].due_date', 'required');

SELECT pg_temp.expect_plan_error('NF-1 Center B cannot save a plan on Center A enrollment',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000b','0000000a-0000-0000-0000-000000000e01',
     'USD','100','2026-11-01','2026-11-30',
     '[{"amount":"100","currency":"USD","due_date":"2026-11-10"}]')$q$,
  'enrollment_id', 'not_found');

-- Several problems are reported together, not one at a time
DO $$
DECLARE det TEXT;
BEGIN
    PERFORM save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
       'USD','100','2026-11-01','2026-11-30',
       '[{"amount":"0","currency":"USD"},{"amount":"40","currency":"LBP","due_date":"2026-11-25"}]');
    RAISE EXCEPTION 'FAIL  multiple errors — save was accepted';
EXCEPTION WHEN invalid_parameter_value THEN
    GET STACKED DIAGNOSTICS det = PG_EXCEPTION_DETAIL;
    IF jsonb_array_length(det::jsonb) < 3 THEN
        RAISE EXCEPTION 'FAIL  multiple errors — got only %', det;
    END IF;
    RAISE NOTICE 'PASS  all problems reported at once (% errors)', jsonb_array_length(det::jsonb);
END $$;

-- Editing an UNPAID plan is allowed: re-save replaces its installments
SELECT save_tuition_plan(
  '00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-000000000e01',
  'USD', '100', '2026-10-01', '2026-10-31',
  '[{"amount":"50","currency":"USD","due_date":"2026-10-10"},
    {"amount":"25","currency":"USD","due_date":"2026-10-20"},
    {"amount":"25","currency":"USD","due_date":"2026-10-30"}]');
SELECT pg_temp.expect_eq('Unpaid plan can be edited (now 50+25+25)',
  (SELECT string_agg(i.amount::text, '+' ORDER BY i.seq_no) FROM installments i JOIN tuition_plans p ON p.id = i.tuition_plan_id
    WHERE p.enrollment_id = '0000000a-0000-0000-0000-000000000e01' AND p.period_start = '2026-10-01'), '50+25+25');

-- =====================================================================
-- TC-4.4  Plan with USD 30 allocated cannot be overwritten
-- =====================================================================
INSERT INTO payments (id, center_id, submission_id, family_id, currency, amount, channel, received_on) VALUES
  ('0000000a-0000-0000-0000-000000000901', '00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
   '0000000a-0000-0000-0000-000000000f01', 'USD', 30, 'whish', '2026-10-10');
INSERT INTO payment_allocations (center_id, payment_id, installment_id, currency, amount)
SELECT '00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-000000000901', i.id, 'USD', 30
  FROM installments i JOIN tuition_plans p ON p.id = i.tuition_plan_id
 WHERE p.enrollment_id = '0000000a-0000-0000-0000-000000000e01' AND p.period_start = '2026-10-01' AND i.seq_no = 1;

SELECT pg_temp.expect_plan_error('TC-4.4 overwrite a plan with payments',
  $q$SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01',
     'USD','100','2026-10-01','2026-10-31',
     '[{"amount":"100","currency":"USD","due_date":"2026-10-10"}]')$q$,
  'plan', 'plan_has_payments');
SELECT pg_temp.expect_eq('TC-4.4 original plan and allocation unchanged',
  (SELECT string_agg(i.amount::text, '+' ORDER BY i.seq_no) FROM installments i JOIN tuition_plans p ON p.id = i.tuition_plan_id
    WHERE p.enrollment_id = '0000000a-0000-0000-0000-000000000e01' AND p.period_start = '2026-10-01')
  || ' / allocated ' || (SELECT sum(amount)::text FROM payment_allocations), '50+25+25 / allocated 30');

-- =====================================================================
-- Safety net: bypassing the function still can't commit a bad total
-- =====================================================================
DO $$
BEGIN
    BEGIN
        INSERT INTO tuition_plans (id, center_id, enrollment_id, currency, agreed_amount, period_start, period_end)
        VALUES ('0000000a-0000-0000-0000-000000000b09', '00000000-0000-0000-0000-00000000000a',
                '0000000a-0000-0000-0000-000000000e01', 'USD', 100, '2026-12-01', '2026-12-31');
        INSERT INTO installments (center_id, tuition_plan_id, seq_no, currency, amount, due_date)
        VALUES ('00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-000000000b09', 1, 'USD', 90, '2026-12-10');
        SET CONSTRAINTS ALL IMMEDIATE;   -- what COMMIT would do
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE 'PASS  direct insert with wrong total rejected at commit (%)', SQLERRM;
        RETURN;
    END;
    RAISE EXCEPTION 'FAIL  direct insert with wrong total was accepted';
END $$;
SET CONSTRAINTS ALL DEFERRED;

-- Everything saved by the function passes the commit-time check too
SET CONSTRAINTS ALL IMMEDIATE;
SET CONSTRAINTS ALL DEFERRED;
DO $$ BEGIN RAISE NOTICE 'PASS  all saved plans pass the commit-time total check'; END $$;

DO $$ BEGIN RAISE NOTICE '=== ALL TD-11 TESTS PASSED ==='; END $$;

ROLLBACK;
