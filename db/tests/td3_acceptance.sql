-- =====================================================================
-- TD-3 acceptance tests. Run AFTER 001_init_schema.sql on an empty DB:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/tests/td3_acceptance.sql
-- Any failure raises an exception and psql exits non-zero (CI-friendly).
-- Runs inside a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

CREATE FUNCTION pg_temp.expect_fail(label TEXT, stmt TEXT) RETURNS VOID
LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE stmt;
    EXCEPTION WHEN others THEN
        RAISE NOTICE 'PASS  %  (rejected: %)', label, SQLERRM;
        RETURN;
    END;
    RAISE EXCEPTION 'FAIL  %  — statement was accepted but should be rejected', label;
END $$;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got NUMERIC, want NUMERIC) RETURNS VOID
LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN
        RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want;
    END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;

-- =====================================================================
-- AC1: every table except centers has a NOT NULL center_id
-- =====================================================================
DO $$
DECLARE bad TEXT;
BEGIN
    SELECT string_agg(t.table_name, ', ') INTO bad
    FROM information_schema.tables t
    LEFT JOIN information_schema.columns c
           ON c.table_schema = t.table_schema AND c.table_name = t.table_name
          AND c.column_name = 'center_id'
    WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'
      AND t.table_name <> 'centers'
      AND (c.column_name IS NULL OR c.is_nullable = 'YES');
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'FAIL  AC1 — tables missing NOT NULL center_id: %', bad;
    END IF;
    RAISE NOTICE 'PASS  AC1  every table except centers has NOT NULL center_id';
END $$;

-- AC1b: every foreign key between center-scoped tables includes center_id
DO $$
DECLARE bad TEXT;
BEGIN
    SELECT string_agg(conrelid::regclass || '.' || conname, ', ') INTO bad
    FROM pg_constraint con
    WHERE contype = 'f' AND connamespace = 'public'::regnamespace
      AND confrelid <> 'centers'::regclass
      AND NOT EXISTS (
          SELECT 1 FROM unnest(con.conkey) k
          JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k
          WHERE a.attname = 'center_id');
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'FAIL  AC1b — FKs without center_id: %', bad;
    END IF;
    RAISE NOTICE 'PASS  AC1b every foreign key is center-scoped (NF-1)';
END $$;

-- =====================================================================
-- AC2: exact money type
-- =====================================================================
DO $$
DECLARE bad TEXT;
BEGIN
    SELECT string_agg(table_name || '.' || column_name, ', ') INTO bad
    FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name NOT IN (SELECT table_name FROM information_schema.views WHERE table_schema='public')
      AND data_type IN ('real', 'double precision', 'money');
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'FAIL  AC2a — float columns: %', bad; END IF;
    RAISE NOTICE 'PASS  AC2a no float columns in schema';

    SELECT string_agg(table_name || '.' || column_name, ', ') INTO bad
    FROM information_schema.columns
    WHERE table_schema = 'public' AND column_name LIKE '%amount%'
      AND table_name NOT IN (SELECT table_name FROM information_schema.views WHERE table_schema='public')
      AND coalesce(domain_name, '') <> 'money_amount';
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'FAIL  AC2b — amount columns not money_amount: %', bad; END IF;
    RAISE NOTICE 'PASS  AC2b all amount columns use money_amount (exact NUMERIC)';

    IF (0.10::money_amount + 0.20::money_amount) <> 0.30 THEN
        RAISE EXCEPTION 'FAIL  exact arithmetic';
    END IF;
    RAISE NOTICE 'PASS  AC2c 0.10 + 0.20 = 0.30 exactly';
END $$;

-- =====================================================================
-- Fixtures: Center A (the spec's example scenario) and Center B
-- =====================================================================
INSERT INTO centers (id, name) VALUES
  ('00000000-0000-0000-0000-00000000000a', 'Center A'),
  ('00000000-0000-0000-0000-00000000000b', 'Center B');

INSERT INTO staff (id, center_id, full_name, email, role) VALUES
  ('0000000a-0000-0000-0000-000000000701', '00000000-0000-0000-0000-00000000000a', 'Karim', 'karim@a.test', 'staff');

INSERT INTO families (id, center_id, parent_name, phone, preferred_language) VALUES
  ('0000000a-0000-0000-0000-000000000f01', '00000000-0000-0000-0000-00000000000a', 'Nour', '+96170000000', 'fr'),
  ('0000000b-0000-0000-0000-000000000f01', '00000000-0000-0000-0000-00000000000b', 'Family B', NULL, NULL);

INSERT INTO students (id, center_id, family_id, first_name, last_name) VALUES
  ('0000000a-0000-0000-0000-000000000501', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000f01', 'Sara', 'K');

INSERT INTO classes (id, center_id, name, bac_track, exam_period, max_enrollment, weekday, start_time, end_time, start_date)
VALUES ('0000000a-0000-0000-0000-000000000c01', '00000000-0000-0000-0000-00000000000a',
        'Math GS', 'general_sciences', 'June official exams', 20, 2, '16:00', '17:30', '2026-10-01');

INSERT INTO class_occurrences (id, center_id, class_id, starts_at, ends_at) VALUES
  ('0000000a-0000-0000-0000-000000000d01', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000c01', '2026-10-06 16:00+03', '2026-10-06 17:30+03'),
  ('0000000a-0000-0000-0000-000000000d02', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000c01', '2026-10-13 16:00+03', '2026-10-13 17:30+03');

-- FR-1: enrollment carries agreed tuition USD 100
INSERT INTO enrollments (id, center_id, class_id, student_id, tuition_currency, tuition_amount) VALUES
  ('0000000a-0000-0000-0000-000000000e01', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000c01', '0000000a-0000-0000-0000-000000000501', 'USD', 100);

-- FR-8 / TC-4.1: USD 100 plan = USD 60 (due yesterday) + USD 40 (due in 14 days)
INSERT INTO tuition_plans (id, center_id, enrollment_id, currency, agreed_amount, period_start, period_end) VALUES
  ('0000000a-0000-0000-0000-000000000b01', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000e01', 'USD', 100, '2026-10-01', '2026-10-31');

INSERT INTO installments (id, center_id, tuition_plan_id, seq_no, currency, amount, due_date) VALUES
  ('0000000a-0000-0000-0000-000000000a01', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000b01', 1, 'USD', 60, (now() AT TIME ZONE 'Asia/Beirut')::date - 1),
  ('0000000a-0000-0000-0000-000000000a02', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000b01', 2, 'USD', 40, (now() AT TIME ZONE 'Asia/Beirut')::date + 14);

-- FR-10 / TC-5.1: USD 30 received by Whish, allocated to installment 1
INSERT INTO payments (id, center_id, submission_id, family_id, currency, amount, channel, received_on) VALUES
  ('0000000a-0000-0000-0000-000000000901', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-00000000aa01', '0000000a-0000-0000-0000-000000000f01', 'USD', 30, 'whish', '2026-10-10'),
  ('0000000a-0000-0000-0000-000000000902', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-00000000aa02', '0000000a-0000-0000-0000-000000000f01', 'LBP', 1000000, 'omt', '2026-10-10'),
  ('0000000a-0000-0000-0000-000000000903', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-00000000aa03', '0000000a-0000-0000-0000-000000000f01', 'USD', 50, 'cash', '2026-10-12');

INSERT INTO payment_allocations (center_id, payment_id, installment_id, currency, amount) VALUES
  ('00000000-0000-0000-0000-00000000000a', '0000000a-0000-0000-0000-000000000901',
   '0000000a-0000-0000-0000-000000000a01', 'USD', 30);

-- FR-5: attendance defaults to Unmarked; one absence, one present
INSERT INTO attendance (id, center_id, occurrence_id, student_id) VALUES
  ('0000000a-0000-0000-0000-000000000801', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000d01', '0000000a-0000-0000-0000-000000000501'),
  ('0000000a-0000-0000-0000-000000000802', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000d02', '0000000a-0000-0000-0000-000000000501');

DO $$
BEGIN
    IF (SELECT count(*) FROM attendance WHERE status = 'unmarked') <> 2 THEN
        RAISE EXCEPTION 'FAIL  FR-5 attendance should default to unmarked';
    END IF;
    RAISE NOTICE 'PASS  FR-5 / TC-3.2 attendance defaults to Unmarked, never Absent';
END $$;

UPDATE attendance SET status = 'absent'  WHERE id = '0000000a-0000-0000-0000-000000000801';
UPDATE attendance SET status = 'present' WHERE id = '0000000a-0000-0000-0000-000000000802';

-- FR-6: one pending makeup for the absence
INSERT INTO makeups (id, center_id, student_id, missed_attendance_id) VALUES
  ('0000000a-0000-0000-0000-000000000601', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000501', '0000000a-0000-0000-0000-000000000801');

DO $$ BEGIN RAISE NOTICE 'PASS  valid scenario data accepted (USD 2 dp, LBP 0 dp, Whish/OMT/cash)'; END $$;

-- =====================================================================
-- FR-12 / TC-6.1: USD 30 overdue, USD 70 outstanding
-- =====================================================================
SELECT pg_temp.expect_eq('TC-6.1 outstanding total',
    (SELECT sum(remaining) FROM installment_balances WHERE family_id = '0000000a-0000-0000-0000-000000000f01'), 70);
SELECT pg_temp.expect_eq('TC-6.1 overdue only (future USD 40 not overdue)',
    (SELECT sum(remaining) FROM installment_balances
      WHERE family_id = '0000000a-0000-0000-0000-000000000f01' AND is_overdue), 30);

-- =====================================================================
-- Negative tests — the database must refuse all of these
-- =====================================================================

-- Money precision (AC2, NF-6, A2)
SELECT pg_temp.expect_fail('AC2  USD with 3 decimals',
  $q$INSERT INTO payments (center_id, submission_id, family_id, currency, amount, channel, received_on)
     VALUES ('00000000-0000-0000-0000-00000000000a', gen_random_uuid(), '0000000a-0000-0000-0000-000000000f01','USD',10.505,'cash',CURRENT_DATE)$q$);
SELECT pg_temp.expect_fail('AC2  LBP with decimals',
  $q$INSERT INTO payments (center_id, submission_id, family_id, currency, amount, channel, received_on)
     VALUES ('00000000-0000-0000-0000-00000000000a', gen_random_uuid(), '0000000a-0000-0000-0000-000000000f01','LBP',1500.50,'cash',CURRENT_DATE)$q$);

-- Center scoping (AC1, NF-1, TC-8.4)
SELECT pg_temp.expect_fail('AC1  NULL center_id',
  $q$INSERT INTO families (center_id, parent_name) VALUES (NULL, 'Nobody')$q$);
SELECT pg_temp.expect_fail('NF-1 student in A linked to family in B',
  $q$INSERT INTO students (center_id, family_id, first_name, last_name)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000b-0000-0000-0000-000000000f01','X','Y')$q$);
SELECT pg_temp.expect_fail('NF-1 payment in B for family in A',
  $q$INSERT INTO payments (center_id, submission_id, family_id, currency, amount, channel, received_on)
     VALUES ('00000000-0000-0000-0000-00000000000b', gen_random_uuid(), '0000000a-0000-0000-0000-000000000f01','USD',10,'cash',CURRENT_DATE)$q$);

-- Classes (FR-2, EX-2.1 / TC-2.2)
SELECT pg_temp.expect_fail('TC-2.2 capacity 0',
  $q$INSERT INTO classes (center_id, name, max_enrollment, weekday, start_time, end_time, start_date)
     VALUES ('00000000-0000-0000-0000-00000000000a','X',0,1,'10:00','11:00','2026-11-01')$q$);
SELECT pg_temp.expect_fail('TC-2.2 capacity -1',
  $q$INSERT INTO classes (center_id, name, max_enrollment, weekday, start_time, end_time, start_date)
     VALUES ('00000000-0000-0000-0000-00000000000a','X',-1,1,'10:00','11:00','2026-11-01')$q$);
SELECT pg_temp.expect_fail('TC-2.2 missing schedule',
  $q$INSERT INTO classes (center_id, name, max_enrollment, start_date)
     VALUES ('00000000-0000-0000-0000-00000000000a','X',20,'2026-11-01')$q$);

-- Enrollment (FR-1)
SELECT pg_temp.expect_fail('FR-1 duplicate confirmed enrollment',
  $q$INSERT INTO enrollments (center_id, class_id, student_id, tuition_currency, tuition_amount)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000c01',
             '0000000a-0000-0000-0000-000000000501','USD',100)$q$);

-- Attendance + makeups (FR-6, TC-3.4)
SELECT pg_temp.expect_fail('TC-3.4 second active makeup for same absence',
  $q$INSERT INTO makeups (center_id, student_id, missed_attendance_id)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000501',
             '0000000a-0000-0000-0000-000000000801')$q$);
SELECT pg_temp.expect_fail('FR-6 makeup for a PRESENT attendance',
  $q$INSERT INTO makeups (center_id, student_id, missed_attendance_id)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000501',
             '0000000a-0000-0000-0000-000000000802')$q$);
SELECT pg_temp.expect_fail('FR-6 makeup marked booked with no occurrence',
  $q$UPDATE makeups SET status = 'booked' WHERE id = '0000000a-0000-0000-0000-000000000601'$q$);
SELECT pg_temp.expect_fail('FR-6 flipping a linked absence to present',
  $q$UPDATE attendance SET status = 'present' WHERE id = '0000000a-0000-0000-0000-000000000801'$q$);

-- Tuition plans (FR-8, FR-9, TC-4.3, TC-4.4)
SELECT pg_temp.expect_fail('FR-8 LBP plan on a USD enrollment',
  $q$INSERT INTO tuition_plans (center_id, enrollment_id, currency, agreed_amount, period_start, period_end)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01','LBP',9000000,'2026-11-01','2026-11-30')$q$);
-- A second, UNPAID plan so TC-4.3 tests field rules, not the paid-plan guard
INSERT INTO tuition_plans (id, center_id, enrollment_id, currency, agreed_amount, period_start, period_end) VALUES
  ('0000000a-0000-0000-0000-000000000b02', '00000000-0000-0000-0000-00000000000a',
   '0000000a-0000-0000-0000-000000000e01', 'USD', 100, '2026-11-01', '2026-11-30');
SELECT pg_temp.expect_fail('TC-4.3 zero installment amount',
  $q$INSERT INTO installments (center_id, tuition_plan_id, seq_no, currency, amount, due_date)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000b02',1,'USD',0,'2026-11-10')$q$);
SELECT pg_temp.expect_fail('TC-4.3 missing due date',
  $q$INSERT INTO installments (center_id, tuition_plan_id, seq_no, currency, amount, due_date)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000b02',1,'USD',50,NULL)$q$);
SELECT pg_temp.expect_fail('TC-4.3 LBP installment on a USD plan',
  $q$INSERT INTO installments (center_id, tuition_plan_id, seq_no, currency, amount, due_date)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000b02',1,'LBP',4000000,'2026-11-10')$q$);
SELECT pg_temp.expect_fail('TC-4.4 edit installment of a paid plan',
  $q$UPDATE installments SET amount = 50 WHERE id = '0000000a-0000-0000-0000-000000000a02'$q$);
SELECT pg_temp.expect_fail('TC-4.4 delete installment of a paid plan',
  $q$DELETE FROM installments WHERE id = '0000000a-0000-0000-0000-000000000a02'$q$);
SELECT pg_temp.expect_fail('TC-4.4 add installment to a paid plan',
  $q$INSERT INTO installments (center_id, tuition_plan_id, seq_no, currency, amount, due_date)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000b01',3,'USD',10,'2026-12-01')$q$);
SELECT pg_temp.expect_fail('TC-4.4 change agreed amount of a paid plan',
  $q$UPDATE tuition_plans SET agreed_amount = 120 WHERE id = '0000000a-0000-0000-0000-000000000b01'$q$);

-- Payments (FR-10, FR-11, TC-5.2 to TC-5.4)
SELECT pg_temp.expect_fail('TC-5.2 same submission_id saved twice',
  $q$INSERT INTO payments (center_id, submission_id, family_id, currency, amount, channel, received_on)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-00000000aa01',
             '0000000a-0000-0000-0000-000000000f01','USD',30,'whish','2026-10-10')$q$);
SELECT pg_temp.expect_fail('TC-5.3 LBP payment allocated to USD installment',
  $q$INSERT INTO payment_allocations (center_id, payment_id, installment_id, currency, amount)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000902',
             '0000000a-0000-0000-0000-000000000a02','LBP',10)$q$);
SELECT pg_temp.expect_fail('TC-5.4 allocate USD 40 when USD 30 outstanding',
  $q$INSERT INTO payment_allocations (center_id, payment_id, installment_id, currency, amount)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000903',
             '0000000a-0000-0000-0000-000000000a01','USD',40)$q$);
SELECT pg_temp.expect_fail('FR-10 allocate more than the payment itself',
  $q$INSERT INTO payment_allocations (center_id, payment_id, installment_id, currency, amount)
     VALUES ('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000901',
             '0000000a-0000-0000-0000-000000000a02','USD',10)$q$);
SELECT pg_temp.expect_fail('TC-5.4 negative payment amount',
  $q$INSERT INTO payments (center_id, submission_id, family_id, currency, amount, channel, received_on)
     VALUES ('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),'0000000a-0000-0000-0000-000000000f01','USD',-5,'cash',CURRENT_DATE)$q$);
SELECT pg_temp.expect_fail('TC-5.4 unsupported channel (card)',
  $q$INSERT INTO payments (center_id, submission_id, family_id, currency, amount, channel, received_on)
     VALUES ('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),'0000000a-0000-0000-0000-000000000f01','USD',5,'card',CURRENT_DATE)$q$);

-- Balance unchanged after all rejected attempts (TC-5.4 "balance stays USD 30")
SELECT pg_temp.expect_eq('TC-5.4 installment 1 still USD 30 outstanding',
    (SELECT remaining FROM installment_balances WHERE installment_id = '0000000a-0000-0000-0000-000000000a01'), 30);

DO $$ BEGIN RAISE NOTICE '=== ALL TD-3 TESTS PASSED ==='; END $$;

ROLLBACK;
