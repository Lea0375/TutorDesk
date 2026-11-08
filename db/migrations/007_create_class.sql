-- =====================================================================
-- TutorDesk — TD-6: Create class with schedule and capacity validation
-- Traces to: FR-2, UC-2, EX-2.1 (TC-2.2), EX-2.3
-- Builds on 001_init_schema.sql (TD-3). Works with or without 002 (TD-11).
--
-- create_class(center, submission_id, form) — the ONE way the app creates
-- a class. Checks every field first; if anything is wrong it saves
-- NOTHING and returns every problem with the field it belongs to, e.g.
--   [{"field":"max_enrollment","code":"not_an_integer","message":"..."}]
-- On success it returns the saved class (so the app can show its values).
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- Helpers (shared with TD-11; OR REPLACE so this file runs either way)
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION field_error(field TEXT, code TEXT, message TEXT) RETURNS JSONB
LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_build_object('field', field, 'code', code, 'message', message);
$$;

CREATE OR REPLACE FUNCTION try_date(t TEXT) RETURNS DATE
LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF t IS NULL OR t !~ '^\d{4}-\d{2}-\d{2}$' THEN RETURN NULL; END IF;   -- ISO only: 2026-10-10
    RETURN t::date;
EXCEPTION WHEN others THEN
    RETURN NULL;   -- e.g. 2026-02-30
END $$;

-- "16:00" or "16:00:00", 24-hour clock
CREATE OR REPLACE FUNCTION try_time(t TEXT) RETURNS TIME
LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF t IS NULL OR t !~ '^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$' THEN RETURN NULL; END IF;
    RETURN t::time;
END $$;

-- Strict whole number: "20" yes; "2.5", "20.0", "abc", "" no.
-- Returns NULL when it is not a whole number at all.
CREATE OR REPLACE FUNCTION try_int(t TEXT) RETURNS BIGINT
LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF t IS NULL OR btrim(t) !~ '^-?\d{1,15}$' THEN RETURN NULL; END IF;
    RETURN btrim(t)::bigint;
END $$;

-- ---------------------------------------------------------------------
-- create_class
--   p_submission_id: generated once by the form; a retried Save with the
--   same id returns the class already created instead of a duplicate (EX-2.3).
--   p_form: {"name":"Math GS","subject":"Math","level":"Grade 12",
--            "bac_track":"general_sciences","exam_period":"June official exams",
--            "max_enrollment":20,"weekday":2,"start_time":"16:00","end_time":"17:30",
--            "start_date":"2026-11-10","end_date":"2027-06-15","tutor_id":null}
--   Returns {"created": true|false, "class": {...saved values...}}
-- ---------------------------------------------------------------------
CREATE FUNCTION create_class(
    p_center_id      UUID,
    p_submission_id  UUID,
    p_form           JSONB
) RETURNS JSONB
LANGUAGE plpgsql AS $$
DECLARE
    errors      JSONB := '[]'::jsonb;
    existing    classes%ROWTYPE;
    saved       classes%ROWTYPE;
    v_name      TEXT;
    v_cap       BIGINT;
    v_cap_txt   TEXT;
    v_weekday   BIGINT;
    v_start_t   TIME;
    v_end_t     TIME;
    v_start_d   DATE;
    v_end_d     DATE;
    v_track     TEXT;
    v_tutor     UUID;
BEGIN
    -- Retried submission → return what was already saved (EX-2.3)
    IF p_submission_id IS NULL THEN
        errors := errors || field_error('submission_id', 'required', 'Missing submission id');
    ELSE
        SELECT * INTO existing FROM classes
         WHERE center_id = p_center_id AND submission_id = p_submission_id;
        IF FOUND THEN
            RETURN jsonb_build_object('created', false, 'class', to_jsonb(existing));
        END IF;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM centers WHERE id = p_center_id) THEN
        errors := errors || field_error('center_id', 'not_found', 'Center not found');
    END IF;

    IF p_form IS NULL OR jsonb_typeof(p_form) <> 'object' THEN
        p_form := '{}'::jsonb;
    END IF;

    -- Name
    v_name := nullif(btrim(p_form ->> 'name'), '');
    IF v_name IS NULL THEN
        errors := errors || field_error('name', 'required', 'Class name is required');
    END IF;

    -- Maximum enrollment: positive whole number (FR-2, TC-2.2: 0, -1, 2.5 rejected)
    v_cap_txt := p_form ->> 'max_enrollment';
    v_cap := try_int(v_cap_txt);
    IF v_cap_txt IS NULL OR btrim(v_cap_txt) = '' THEN
        errors := errors || field_error('max_enrollment', 'required', 'Maximum enrollment is required');
    ELSIF v_cap IS NULL THEN
        errors := errors || field_error('max_enrollment', 'not_an_integer',
            'Maximum enrollment must be a whole number (e.g. 20)');
    ELSIF v_cap <= 0 THEN
        errors := errors || field_error('max_enrollment', 'must_be_positive',
            'Maximum enrollment must be at least 1');
    ELSIF v_cap > 10000 THEN
        errors := errors || field_error('max_enrollment', 'too_large',
            'Maximum enrollment cannot exceed 10000');
    END IF;

    -- Schedule (FR-2, EX-2.1: no schedule → rejected)
    IF p_form ->> 'weekday' IS NULL THEN
        errors := errors || field_error('weekday', 'required', 'Choose the day of the week');
    ELSE
        v_weekday := try_int(p_form ->> 'weekday');
        IF v_weekday IS NULL OR v_weekday NOT BETWEEN 0 AND 6 THEN
            errors := errors || field_error('weekday', 'invalid', 'Day must be 0 (Sunday) to 6 (Saturday)');
        END IF;
    END IF;

    v_start_t := try_time(p_form ->> 'start_time');
    IF v_start_t IS NULL THEN
        errors := errors || field_error('start_time',
            CASE WHEN p_form ->> 'start_time' IS NULL THEN 'required' ELSE 'invalid' END,
            'A valid start time (HH:MM) is required');
    END IF;

    v_end_t := try_time(p_form ->> 'end_time');
    IF v_end_t IS NULL THEN
        errors := errors || field_error('end_time',
            CASE WHEN p_form ->> 'end_time' IS NULL THEN 'required' ELSE 'invalid' END,
            'A valid end time (HH:MM) is required');
    ELSIF v_start_t IS NOT NULL AND v_end_t <= v_start_t THEN
        errors := errors || field_error('end_time', 'before_start', 'End time must be after start time');
    END IF;

    v_start_d := try_date(p_form ->> 'start_date');
    IF v_start_d IS NULL THEN
        errors := errors || field_error('start_date',
            CASE WHEN p_form ->> 'start_date' IS NULL THEN 'required' ELSE 'invalid' END,
            'A valid start date (YYYY-MM-DD) is required');
    END IF;

    IF nullif(p_form ->> 'end_date', '') IS NOT NULL THEN
        v_end_d := try_date(p_form ->> 'end_date');
        IF v_end_d IS NULL THEN
            errors := errors || field_error('end_date', 'invalid', 'End date must be YYYY-MM-DD');
        ELSIF v_start_d IS NOT NULL AND v_end_d < v_start_d THEN
            errors := errors || field_error('end_date', 'before_start', 'End date is before the start date');
        END IF;
    END IF;

    -- Optional: Bac track (template values come with TD-7)
    v_track := nullif(p_form ->> 'bac_track', '');
    IF v_track IS NOT NULL AND v_track NOT IN
       (SELECT unnest(enum_range(NULL::bac_track))::text) THEN
        errors := errors || field_error('bac_track', 'invalid', 'Unknown Baccalaureate track');
    END IF;

    -- Optional: tutor must be staff of THIS center (NF-1)
    IF nullif(p_form ->> 'tutor_id', '') IS NOT NULL THEN
        BEGIN
            v_tutor := (p_form ->> 'tutor_id')::uuid;
        EXCEPTION WHEN others THEN
            v_tutor := NULL;
        END;
        IF v_tutor IS NULL OR NOT EXISTS
           (SELECT 1 FROM staff WHERE id = v_tutor AND center_id = p_center_id) THEN
            errors := errors || field_error('tutor_id', 'not_found', 'Tutor not found');
        END IF;
    END IF;

    -- Anything wrong: save NOTHING, name every invalid field
    IF jsonb_array_length(errors) > 0 THEN
        RAISE EXCEPTION 'class_invalid' USING ERRCODE = '22023', DETAIL = errors::text;
    END IF;

    BEGIN
        INSERT INTO classes (center_id, submission_id, name, subject, level, bac_track, exam_period,
                             max_enrollment, weekday, start_time, end_time, start_date, end_date, tutor_id)
        VALUES (p_center_id, p_submission_id, v_name,
                nullif(btrim(p_form ->> 'subject'), ''), nullif(btrim(p_form ->> 'level'), ''),
                v_track::bac_track, nullif(btrim(p_form ->> 'exam_period'), ''),
                v_cap, v_weekday, v_start_t, v_end_t, v_start_d, v_end_d, v_tutor)
        RETURNING * INTO saved;
    EXCEPTION WHEN unique_violation THEN
        -- Two identical submissions at the same moment: the other one won
        SELECT * INTO saved FROM classes
         WHERE center_id = p_center_id AND submission_id = p_submission_id;
        RETURN jsonb_build_object('created', false, 'class', to_jsonb(saved));
    END;

    RETURN jsonb_build_object('created', true, 'class', to_jsonb(saved));
END $$;

COMMIT;
