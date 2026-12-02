-- TD-16 / FR-6, FR-4 / TC-3.1, TC-3.3, TC-3.4
-- Compatibility follows the A1 proposal in TD2/docs/decisions/TD2_rules.md.
BEGIN;
CREATE FUNCTION td16_makeup_candidates(p_center UUID, p_absence UUID)
RETURNS SETOF occurrence_availability LANGUAGE sql STABLE SECURITY INVOKER AS $$
    SELECT av.* FROM attendance a
    JOIN class_occurrences missed ON missed.center_id=a.center_id AND missed.id=a.occurrence_id
    JOIN classes source ON source.center_id=missed.center_id AND source.id=missed.class_id
    JOIN occurrence_availability av ON av.center_id=a.center_id
    JOIN classes target ON target.center_id=av.center_id AND target.id=av.class_id
    WHERE a.center_id=p_center AND a.id=p_absence AND a.status='absent'
      AND av.occurrence_id<>a.occurrence_id AND av.status='scheduled' AND av.starts_at>clock_timestamp()
      AND nullif(lower(btrim(source.subject)),'') IS NOT NULL
      AND nullif(lower(btrim(source.level)),'') IS NOT NULL
      AND lower(btrim(source.subject))=lower(btrim(target.subject))
      AND lower(btrim(source.level))=lower(btrim(target.level))
      AND source.bac_track IS NOT DISTINCT FROM target.bac_track
      AND NOT EXISTS (SELECT 1 FROM enrollments e JOIN center_settings ctr ON ctr.id=e.center_id
          WHERE e.center_id=a.center_id AND e.student_id=a.student_id AND e.class_id=av.class_id
          AND e.status='confirmed' AND e.enrolled_on <= (av.starts_at AT TIME ZONE ctr.timezone)::date
          AND (e.ended_on IS NULL OR e.ended_on >= (av.starts_at AT TIME ZONE ctr.timezone)::date))
      AND NOT EXISTS (SELECT 1 FROM makeups m WHERE m.center_id=a.center_id AND m.student_id=a.student_id
          AND m.makeup_occurrence_id=av.occurrence_id AND m.status='booked')
    ORDER BY av.starts_at,av.occurrence_id;
$$;

CREATE FUNCTION td16_book_makeup(p_center UUID,p_absence UUID,p_destination UUID)
RETURNS TABLE(outcome TEXT,makeup_id UUID) LANGUAGE plpgsql VOLATILE SECURITY INVOKER AS $$
DECLARE
    a attendance%ROWTYPE;
    existing makeups%ROWTYPE;
    candidate occurrence_availability%ROWTYPE;
    destination_class UUID;
    constraint_name TEXT;
BEGIN
    -- Serialize requests for the same absence, including two different destinations.
    SELECT * INTO a FROM attendance WHERE center_id=p_center AND id=p_absence FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Absence not found' USING ERRCODE='P0002'; END IF;
    IF a.status<>'absent' THEN RAISE EXCEPTION 'Only an explicit absence permits a makeup' USING ERRCODE='22023'; END IF;
    SELECT * INTO existing FROM makeups WHERE center_id=p_center AND missed_attendance_id=a.id
        AND status IN ('pending','booked','completed')
        ORDER BY CASE status WHEN 'completed' THEN 0 WHEN 'booked' THEN 1 ELSE 2 END,created_at,id LIMIT 1 FOR UPDATE;
    IF existing.status IN ('booked','completed') THEN
        RETURN QUERY SELECT 'existing'::TEXT,existing.id;
        RETURN;
    END IF;
    IF existing.id IS NULL THEN
        INSERT INTO makeups(center_id,student_id,missed_attendance_id)
        VALUES(p_center,a.student_id,a.id) RETURNING * INTO existing;
    END IF;
    -- A request without a destination records/retains pending, without reserving a seat.
    IF p_destination IS NULL THEN
        RETURN QUERY SELECT 'pending'::TEXT,existing.id;
        RETURN;
    END IF;
    SELECT o.class_id INTO destination_class FROM class_occurrences o
        WHERE o.center_id=p_center AND o.id=p_destination FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Occurrence not found' USING ERRCODE='P0002'; END IF;
    -- Same class write lock as TD-10. The following statement gets a fresh snapshot.
    UPDATE classes SET updated_at=clock_timestamp() WHERE center_id=p_center AND id=destination_class;
    SELECT * INTO candidate FROM td16_makeup_candidates(p_center,p_absence) WHERE occurrence_id=p_destination;
    IF NOT FOUND THEN RAISE EXCEPTION 'Choose a compatible upcoming occurrence' USING ERRCODE='22023'; END IF;
    IF candidate.available_places<=0 THEN
        RETURN QUERY SELECT 'pending'::TEXT,existing.id;
        RETURN;
    END IF;
    BEGIN
        UPDATE makeups SET makeup_occurrence_id=p_destination,status='booked',updated_at=clock_timestamp()
        WHERE center_id=p_center AND id=existing.id;
    EXCEPTION WHEN check_violation THEN
        GET STACKED DIAGNOSTICS constraint_name=CONSTRAINT_NAME;
        IF constraint_name<>'td10_capacity_limit' THEN RAISE; END IF;
        RETURN QUERY SELECT 'pending'::TEXT,existing.id;
        RETURN;
    END;
    RETURN QUERY SELECT 'booked'::TEXT,existing.id;
END;
$$;
COMMIT;
