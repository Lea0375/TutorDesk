-- =====================================================================
-- TD-6 acceptance tests (FR-2, UC-2, EX-2.1, TC-2.2). Run after migrations:
--   psql ... -P pager=off -v ON_ERROR_STOP=1 -f /tests/td6_acceptance.sql
-- Runs in a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

CREATE FUNCTION pg_temp.expect_class_error(label TEXT, form JSONB, want_field TEXT, want_code TEXT)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE msg TEXT; det TEXT; hit JSONB;
BEGIN
    BEGIN
        PERFORM create_class('00000000-0000-0000-0000-00000000000a', gen_random_uuid(), form);
    EXCEPTION WHEN others THEN
        GET STACKED DIAGNOSTICS msg = MESSAGE_TEXT, det = PG_EXCEPTION_DETAIL;
        IF msg <> 'class_invalid' THEN
            RAISE EXCEPTION 'FAIL  %  — wrong error: %', label, msg;
        END IF;
        SELECT e INTO hit FROM jsonb_array_elements(det::jsonb) e
         WHERE e->>'field' = want_field AND e->>'code' = want_code;
        IF hit IS NULL THEN
            RAISE EXCEPTION 'FAIL  %  — expected % / %, got %', label, want_field, want_code, det;
        END IF;
        RAISE NOTICE 'PASS  %  (% → %)', label, want_field, hit->>'message';
        RETURN;
    END;
    RAISE EXCEPTION 'FAIL  %  — class was saved but should be rejected', label;
END $$;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got TEXT, want TEXT) RETURNS VOID
LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN
        RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want;
    END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;

-- A valid form; each negative test changes one thing in it
CREATE TEMP TABLE good AS SELECT
  '{"name":"Math GS","subject":"Math","bac_track":"general_sciences","exam_period":"June official exams",
    "max_enrollment":20,"weekday":2,"start_time":"16:00","end_time":"17:30",
    "start_date":"2026-11-10","end_date":"2027-06-15"}'::jsonb AS f;

INSERT INTO centers (id, name) VALUES
  ('00000000-0000-0000-0000-00000000000a', 'Center A'),
  ('00000000-0000-0000-0000-00000000000b', 'Center B');
INSERT INTO staff (id, center_id, full_name, email, role) VALUES
  ('0000000a-0000-0000-0000-000000000701', '00000000-0000-0000-0000-00000000000a', 'Tutor A', 'a@a.test', 'staff'),
  ('0000000b-0000-0000-0000-000000000701', '00000000-0000-0000-0000-00000000000b', 'Tutor B', 'b@b.test', 'staff');

-- =====================================================================
-- AC1: capacity 20 with a schedule → saves and shows its values
-- =====================================================================
DO $$
DECLARE r JSONB; c JSONB;
BEGIN
    r := create_class('00000000-0000-0000-0000-00000000000a',
                      '0000000a-0000-0000-0000-00000000aa01', (SELECT f FROM good));
    c := r->'class';
    PERFORM pg_temp.expect_eq('AC1 class created', r->>'created', 'true');
    PERFORM pg_temp.expect_eq('AC1 returns its values',
        concat_ws(' | ', c->>'name', c->>'max_enrollment', c->>'weekday', c->>'start_time',
                  c->>'end_time', c->>'start_date', c->>'bac_track'),
        'Math GS | 20 | 2 | 16:00:00 | 17:30:00 | 2026-11-10 | general_sciences');
    PERFORM pg_temp.expect_eq('AC1 stored in the database',
        (SELECT max_enrollment::text FROM classes WHERE id = (c->>'id')::uuid), '20');
END $$;

-- Capacity sent as text "20" works too (forms often send strings)
SELECT pg_temp.expect_eq('AC1 capacity "20" as text accepted',
  create_class('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
               (SELECT f || '{"max_enrollment":"20"}' FROM good)) ->> 'created', 'true');

-- =====================================================================
-- AC2 / TC-2.2: capacity 0, -1, 2.5 or no schedule → rejected, field named
-- =====================================================================
SELECT pg_temp.expect_class_error('TC-2.2 capacity 0',
  (SELECT f || '{"max_enrollment":0}' FROM good), 'max_enrollment', 'must_be_positive');
SELECT pg_temp.expect_class_error('TC-2.2 capacity -1',
  (SELECT f || '{"max_enrollment":-1}' FROM good), 'max_enrollment', 'must_be_positive');
SELECT pg_temp.expect_class_error('TC-2.2 capacity 2.5',
  (SELECT f || '{"max_enrollment":2.5}' FROM good), 'max_enrollment', 'not_an_integer');
SELECT pg_temp.expect_class_error('TC-2.2 capacity "2.5" as text',
  (SELECT f || '{"max_enrollment":"2.5"}' FROM good), 'max_enrollment', 'not_an_integer');
SELECT pg_temp.expect_class_error('TC-2.2 capacity missing',
  (SELECT f - 'max_enrollment' FROM good), 'max_enrollment', 'required');

SELECT pg_temp.expect_class_error('TC-2.2 no schedule: day',
  (SELECT f - 'weekday' - 'start_time' - 'end_time' FROM good), 'weekday', 'required');
SELECT pg_temp.expect_class_error('TC-2.2 no schedule: start time',
  (SELECT f - 'weekday' - 'start_time' - 'end_time' FROM good), 'start_time', 'required');
SELECT pg_temp.expect_class_error('TC-2.2 no schedule: end time',
  (SELECT f - 'weekday' - 'start_time' - 'end_time' FROM good), 'end_time', 'required');

-- Nothing was saved by any rejected attempt (only the 2 valid classes exist)
SELECT pg_temp.expect_eq('TC-2.2 rejected saves created nothing',
  (SELECT count(*)::text FROM classes), '2');

-- =====================================================================
-- Extra rules
-- =====================================================================
SELECT pg_temp.expect_class_error('Missing class name',
  (SELECT f || '{"name":"  "}' FROM good), 'name', 'required');
SELECT pg_temp.expect_class_error('End time before start time',
  (SELECT f || '{"start_time":"17:30","end_time":"16:00"}' FROM good), 'end_time', 'before_start');
SELECT pg_temp.expect_class_error('Invalid time 25:00',
  (SELECT f || '{"start_time":"25:00"}' FROM good), 'start_time', 'invalid');
SELECT pg_temp.expect_class_error('Weekday 7',
  (SELECT f || '{"weekday":7}' FROM good), 'weekday', 'invalid');
SELECT pg_temp.expect_class_error('Missing start date',
  (SELECT f - 'start_date' FROM good), 'start_date', 'required');
SELECT pg_temp.expect_class_error('End date before start date',
  (SELECT f || '{"end_date":"2026-01-01"}' FROM good), 'end_date', 'before_start');
SELECT pg_temp.expect_class_error('Unknown Bac track',
  (SELECT f || '{"bac_track":"astrology"}' FROM good), 'bac_track', 'invalid');
SELECT pg_temp.expect_class_error('NF-1 tutor from another center',
  (SELECT f || '{"tutor_id":"0000000b-0000-0000-0000-000000000701"}' FROM good), 'tutor_id', 'not_found');

SELECT pg_temp.expect_eq('Tutor from own center accepted',
  create_class('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
     (SELECT f || '{"tutor_id":"0000000a-0000-0000-0000-000000000701"}' FROM good)) -> 'class' ->> 'tutor_id',
  '0000000a-0000-0000-0000-000000000701');

-- Several problems reported together
DO $$
DECLARE det TEXT;
BEGIN
    PERFORM create_class('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
                         '{"max_enrollment":2.5}'::jsonb);
    RAISE EXCEPTION 'FAIL  multiple errors — save was accepted';
EXCEPTION WHEN invalid_parameter_value THEN
    GET STACKED DIAGNOSTICS det = PG_EXCEPTION_DETAIL;
    IF jsonb_array_length(det::jsonb) < 5 THEN
        RAISE EXCEPTION 'FAIL  multiple errors — got only %', det;
    END IF;
    RAISE NOTICE 'PASS  all problems reported at once (% errors)', jsonb_array_length(det::jsonb);
END $$;

-- =====================================================================
-- EX-2.3: Save retried with the same submission id → no duplicate
-- =====================================================================
DO $$
DECLARE r JSONB; before INT;
BEGIN
    SELECT count(*) INTO before FROM classes;
    r := create_class('00000000-0000-0000-0000-00000000000a',
                      '0000000a-0000-0000-0000-00000000aa01', (SELECT f FROM good));
    PERFORM pg_temp.expect_eq('EX-2.3 retry returns the existing class', r->>'created', 'false');
    PERFORM pg_temp.expect_eq('EX-2.3 retry created no duplicate',
        ((SELECT count(*) FROM classes) - before)::text, '0');
END $$;

DO $$ BEGIN RAISE NOTICE '=== ALL TD-6 TESTS PASSED ==='; END $$;

ROLLBACK;
