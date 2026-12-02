-- TD-10 / FR-4 / EX-1.2 / EX-2.2
-- Apply after TD-3, ONE TD-8 migration and TD-9.
BEGIN;

CREATE FUNCTION td10_assert_capacity(p_center_id UUID, p_class_id UUID)
RETURNS VOID LANGUAGE plpgsql VOLATILE SECURITY INVOKER AS $$
DECLARE
    v_capacity INTEGER;
    v_bookings BIGINT;
BEGIN
    SELECT c.max_enrollment INTO v_capacity FROM classes c
    WHERE c.center_id=p_center_id AND c.id=p_class_id;
    IF NOT FOUND THEN RETURN; END IF; -- Invalid references are rejected by TD-3's FKs.

    -- Use TD-8's exact enrollment/date/status interpretation. Do not test
    -- available_places alone: that value can be clamped to zero when full.
    SELECT max(a.confirmed_enrollments + a.confirmed_makeups) INTO v_bookings
    FROM get_occurrence_availability(p_center_id) a
    JOIN class_occurrences o ON o.center_id=a.center_id AND o.id=a.occurrence_id
    WHERE a.class_id=p_class_id AND o.status='scheduled';

    -- Classes can be populated before sessions are generated. Still guard
    -- their confirmed roster; recheck per session when sessions are created.
    IF v_bookings IS NULL THEN
        SELECT count(*) INTO v_bookings FROM enrollments e
        WHERE e.center_id=p_center_id AND e.class_id=p_class_id AND e.status='confirmed';
    END IF;
    IF v_bookings > v_capacity THEN
        RAISE EXCEPTION 'This class is full: % confirmed bookings exceed capacity %. Choose another session or keep a larger capacity.',
            v_bookings, v_capacity
            USING ERRCODE='23514', COLUMN='occurrence_id', CONSTRAINT='td10_capacity_limit';
    END IF;
END;
$$;

CREATE FUNCTION td10_guard_booking() RETURNS TRIGGER
LANGUAGE plpgsql VOLATILE SECURITY INVOKER AS $$
DECLARE
    v_center_settings UUID[] := ARRAY[]::UUID[];
    v_classes UUID[] := ARRAY[]::UUID[];
    v_class UUID;
    v_key RECORD;
BEGIN
    -- Collect BOTH old and new classes when moving an enrollment/makeup.
    IF TG_OP <> 'DELETE' THEN
        IF TG_TABLE_NAME='makeups' THEN
            SELECT o.class_id INTO v_class FROM class_occurrences o
            WHERE o.center_id=NEW.center_id AND o.id=NEW.makeup_occurrence_id
            FOR SHARE; -- Keep the destination class mapping stable while locking it.
        ELSE
            v_class:=NEW.class_id;
        END IF;
        v_center_settings:=array_append(v_center_settings,NEW.center_id);
        v_classes:=array_append(v_classes,v_class);
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF TG_TABLE_NAME='makeups' THEN
            SELECT o.class_id INTO v_class FROM class_occurrences o
            WHERE o.center_id=OLD.center_id AND o.id=OLD.makeup_occurrence_id
            FOR SHARE;
        ELSE
            v_class:=OLD.class_id;
        END IF;
        v_center_settings:=array_append(v_center_settings,OLD.center_id);
        v_classes:=array_append(v_classes,v_class);
    END IF;

    FOR v_key IN
        SELECT c.center_id,c.id FROM classes c
        JOIN (SELECT DISTINCT * FROM unnest(v_center_settings,v_classes) AS k(center_id,class_id)) keys
          ON c.center_id=keys.center_id AND c.id=keys.class_id
        ORDER BY c.id
    LOOP
        IF TG_WHEN='BEFORE' THEN
            -- A real write serializes all capacity-affecting operations on
            -- this class. The lock stays until the surrounding transaction
            -- commits or rolls back, not merely until this function returns.
            -- A write also prevents stale success at REPEATABLE READ: a
            -- conflicting transaction receives a serialization failure.
            UPDATE classes SET updated_at=clock_timestamp()
            WHERE center_id=v_key.center_id AND id=v_key.id;
        ELSE
            -- At READ COMMITTED, this VOLATILE function's fresh SQL query
            -- sees earlier confirmations committed while we waited, PLUS
            -- this operation's own newly written rows.
            PERFORM td10_assert_capacity(v_key.center_id,v_key.id);
        END IF;
    END LOOP;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;

-- Protect direct database writes too, not only the TD-9 form.
CREATE TRIGGER td10_enrollment_lock BEFORE INSERT OR UPDATE OR DELETE ON enrollments
FOR EACH ROW EXECUTE FUNCTION td10_guard_booking();
CREATE TRIGGER td10_enrollment_check AFTER INSERT OR UPDATE OR DELETE ON enrollments
FOR EACH ROW EXECUTE FUNCTION td10_guard_booking();
CREATE TRIGGER td10_makeup_lock BEFORE INSERT OR UPDATE OR DELETE ON makeups
FOR EACH ROW EXECUTE FUNCTION td10_guard_booking();
CREATE TRIGGER td10_makeup_check AFTER INSERT OR UPDATE OR DELETE ON makeups
FOR EACH ROW EXECUTE FUNCTION td10_guard_booking();
CREATE TRIGGER td10_occurrence_lock BEFORE INSERT OR UPDATE OR DELETE ON class_occurrences
FOR EACH ROW EXECUTE FUNCTION td10_guard_booking();
CREATE TRIGGER td10_occurrence_check AFTER INSERT OR UPDATE OR DELETE ON class_occurrences
FOR EACH ROW EXECUTE FUNCTION td10_guard_booking();

CREATE FUNCTION td10_guard_capacity_change() RETURNS TRIGGER
LANGUAGE plpgsql VOLATILE SECURITY INVOKER AS $$
BEGIN
    -- PostgreSQL already holds the same class row's write lock for UPDATE.
    BEGIN
        PERFORM td10_assert_capacity(NEW.center_id,NEW.id);
    EXCEPTION WHEN check_violation THEN
        RAISE EXCEPTION USING MESSAGE='Capacity change rejected. ' || SQLERRM,
            ERRCODE='23514', COLUMN='max_enrollment', CONSTRAINT='td10_capacity_limit';
    END;
    RETURN NEW;
END;
$$;
CREATE TRIGGER td10_capacity_change_check AFTER UPDATE OF max_enrollment ON classes
FOR EACH ROW WHEN (OLD.max_enrollment IS DISTINCT FROM NEW.max_enrollment)
EXECUTE FUNCTION td10_guard_capacity_change();

-- Refuse to activate on existing inconsistent data rather than concealing it.
DO $$
DECLARE c RECORD;
BEGIN
    FOR c IN SELECT center_id,id FROM classes ORDER BY id LOOP
        PERFORM td10_assert_capacity(c.center_id,c.id);
    END LOOP;
END $$;
COMMIT;
