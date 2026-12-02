-- TD-9 / FR-1 / UC-1 / EX-1.1
-- Depends on TD-3 and ONE TD-8 availability migration.
-- Adds no tables and does not replace teammates' schema.
BEGIN;
CREATE FUNCTION create_student_enrollment(
    p_center_id UUID,
    p_occurrence_id UUID,
    p_first_name TEXT,
    p_last_name TEXT,
    p_parent_name TEXT,
    p_phone TEXT,
    p_email TEXT,
    p_tuition_amount NUMERIC,
    p_currency TEXT,
    p_language TEXT DEFAULT 'en'
) RETURNS UUID
LANGUAGE plpgsql VOLATILE SECURITY INVOKER AS $$
DECLARE
    v_class_id UUID;
    v_day DATE;
    v_places BIGINT;
    v_family_id UUID;
    v_student_id UUID;
    v_enrollment_id UUID;
BEGIN
    -- Column diagnostics let the form name exactly which field is missing.
    IF nullif(btrim(p_first_name), '') IS NULL THEN
        RAISE EXCEPTION 'Student first name is required.' USING ERRCODE='23514', COLUMN='first_name';
    END IF;
    IF nullif(btrim(p_last_name), '') IS NULL THEN
        RAISE EXCEPTION 'Student last name is required.' USING ERRCODE='23514', COLUMN='last_name';
    END IF;
    IF nullif(btrim(p_parent_name), '') IS NULL THEN
        RAISE EXCEPTION 'Parent name is required.' USING ERRCODE='23514', COLUMN='parent_name';
    END IF;
    IF nullif(btrim(p_phone), '') IS NULL AND nullif(btrim(p_email), '') IS NULL THEN
        RAISE EXCEPTION 'Parent contact is required: enter a phone number or email.'
            USING ERRCODE='23514', COLUMN='parent_contact';
    END IF;
    IF p_currency IS NULL OR p_currency NOT IN ('USD','LBP') THEN
        RAISE EXCEPTION 'Currency must be USD or LBP.' USING ERRCODE='23514', COLUMN='currency';
    END IF;
    IF p_language IS NULL OR p_language NOT IN ('ar','fr','en') THEN
        RAISE EXCEPTION 'Preferred language must be Arabic, French or English.'
            USING ERRCODE='23514', COLUMN='language';
    END IF;
    IF p_tuition_amount IS NULL OR NOT (p_tuition_amount > 0 AND p_tuition_amount < 10000000000000000)
       OR NOT money_scale_ok(p_tuition_amount, p_currency::currency_code) THEN
        RAISE EXCEPTION 'Agreed tuition must be positive, with at most 2 decimals for USD or no decimals for LBP.'
            USING ERRCODE='23514', COLUMN='tuition_amount';
    END IF;

    SELECT o.class_id, (o.starts_at AT TIME ZONE ctr.timezone)::date
    INTO v_class_id, v_day
    FROM class_occurrences o
    JOIN center_settings ctr ON ctr.id=o.center_id
    JOIN classes c ON c.center_id=o.center_id AND c.id=o.class_id
    WHERE o.center_id=p_center_id AND o.id=p_occurrence_id
      AND o.status='scheduled'
      AND (o.starts_at AT TIME ZONE ctr.timezone)::date >= c.start_date
      AND (c.end_date IS NULL OR (o.starts_at AT TIME ZONE ctr.timezone)::date <= c.end_date);
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Choose a scheduled class session in your center.'
            USING ERRCODE='23514', COLUMN='occurrence_id';
    END IF;

    SELECT a.available_places INTO v_places
    FROM get_occurrence_availability(p_center_id,p_occurrence_id) a;
    IF v_places IS NULL OR v_places <= 0 THEN
        RAISE EXCEPTION 'This class session is full. Choose another session.'
            USING ERRCODE='23514', COLUMN='occurrence_id';
    END IF;
    -- This is the ordinary TD-9 check, NOT concurrency protection.
    -- TD-10 will serialize/recheck confirmation for the last-seat race.

    INSERT INTO families (center_id,parent_name,phone,email,preferred_language)
    VALUES (p_center_id,btrim(p_parent_name),nullif(btrim(p_phone),''),
            nullif(btrim(p_email),''),p_language::language_code)
    RETURNING id INTO v_family_id;

    INSERT INTO students (center_id,family_id,first_name,last_name)
    VALUES (p_center_id,v_family_id,btrim(p_first_name),btrim(p_last_name))
    RETURNING id INTO v_student_id;

    INSERT INTO enrollments (center_id,class_id,student_id,tuition_currency,tuition_amount,enrolled_on)
    VALUES (p_center_id,v_class_id,v_student_id,p_currency::currency_code,p_tuition_amount,v_day)
    RETURNING id INTO v_enrollment_id;

    -- A failure in any insert rolls back all three; schedule is linked through class_id.
    RETURN v_enrollment_id;
END;
$$;
COMMENT ON FUNCTION create_student_enrollment(UUID,UUID,TEXT,TEXT,TEXT,TEXT,TEXT,NUMERIC,TEXT,TEXT) IS
'TD-9: atomically creates a new family, student and confirmed enrollment; requires parent phone or email. Schedule comes from the existing class; enrollment starts on selected session date. Caller must use authenticated center. Last-seat locking is TD-10.';
COMMIT;
