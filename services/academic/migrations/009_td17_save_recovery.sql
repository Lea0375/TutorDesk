-- TD-17 / EX-1.3, EX-2.3, NF-2 / TC-1.4, TC-2.4
BEGIN;
CREATE FUNCTION td17_lock_submission(p_center UUID,p_kind TEXT,p_submission UUID)
RETURNS VOID LANGUAGE plpgsql VOLATILE SECURITY INVOKER AS $$
BEGIN
    IF p_submission IS NULL OR p_kind NOT IN ('class','enrollment') OR p_kind IS NULL THEN
        RAISE EXCEPTION 'Invalid submission' USING ERRCODE='22023';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(p_center::text||':'||p_kind||':'||p_submission::text,430));
END;
$$;

CREATE FUNCTION td17_reconcile_submission(p_center UUID,p_kind TEXT,p_submission UUID)
RETURNS TABLE(state TEXT,record_id UUID) LANGUAGE plpgsql VOLATILE SECURITY INVOKER AS $$
DECLARE saved UUID;
BEGIN
    IF p_submission IS NULL OR p_kind NOT IN ('class','enrollment') OR p_kind IS NULL THEN
        RAISE EXCEPTION 'Invalid submission' USING ERRCODE='22023';
    END IF;
    IF NOT pg_try_advisory_xact_lock(hashtextextended(p_center::text||':'||p_kind||':'||p_submission::text,430)) THEN
        RETURN QUERY SELECT 'unconfirmed'::TEXT,NULL::UUID;
        RETURN;
    END IF;
    IF p_kind='class' THEN
        SELECT id INTO saved FROM classes WHERE center_id=p_center AND submission_id=p_submission;
    ELSE
        SELECT id INTO saved FROM enrollments WHERE center_id=p_center AND submission_id=p_submission;
    END IF;
    RETURN QUERY SELECT CASE WHEN saved IS NULL THEN 'retry' ELSE 'saved' END,saved;
END;
$$;

CREATE FUNCTION td17_create_class(p_center UUID,p_submission UUID,p_form JSONB)
RETURNS JSONB LANGUAGE plpgsql VOLATILE SECURITY INVOKER AS $$
BEGIN
    PERFORM td17_lock_submission(p_center,'class',p_submission);
    RETURN create_class(p_center,p_submission,p_form);
END;
$$;

CREATE FUNCTION td17_create_enrollment(
    p_center UUID,p_submission UUID,p_occurrence UUID,p_first TEXT,p_last TEXT,p_parent TEXT,
    p_phone TEXT,p_email TEXT,p_amount NUMERIC,p_currency TEXT,p_language TEXT DEFAULT 'en'
) RETURNS UUID LANGUAGE plpgsql VOLATILE SECURITY INVOKER AS $$
DECLARE saved UUID;
BEGIN
    PERFORM td17_lock_submission(p_center,'enrollment',p_submission);
    SELECT id INTO saved FROM enrollments WHERE center_id=p_center AND submission_id=p_submission;
    -- Recover before rechecking capacity: the original successful save may have taken the last seat.
    IF saved IS NOT NULL THEN RETURN saved; END IF;
    IF NOT EXISTS(SELECT 1 FROM class_occurrences WHERE center_id=p_center AND id=p_occurrence) THEN
        RAISE EXCEPTION 'Occurrence not found' USING ERRCODE='P0002';
    END IF;
    saved:=create_student_enrollment(p_center,p_occurrence,p_first,p_last,p_parent,p_phone,p_email,p_amount,p_currency,p_language);
    UPDATE enrollments SET submission_id=p_submission WHERE center_id=p_center AND id=saved;
    RETURN saved;
END;
$$;
COMMIT;
