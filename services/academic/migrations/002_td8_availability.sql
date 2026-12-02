-- TD-8: availability per lesson, based on TD-3 (001_init_schema.sql).
-- Read-only calculation. TD-10 must still lock/recheck on confirmation.
BEGIN;
CREATE VIEW occurrence_availability AS
SELECT counts.*,
       confirmed_enrollments + confirmed_makeups AS confirmed_bookings,
       greatest(capacity - confirmed_enrollments - confirmed_makeups, 0)
           AS available_places,
       (confirmed_enrollments + confirmed_makeups >= capacity) AS is_full,
       (confirmed_enrollments + confirmed_makeups > capacity) AS is_overbooked
FROM (
    SELECT o.center_id, o.id AS occurrence_id, o.class_id,
           c.name AS class_name, o.starts_at, o.ends_at, o.status,
           c.max_enrollment AS capacity,
           (SELECT count(*) FROM enrollments e
            WHERE e.center_id = o.center_id AND e.class_id = o.class_id
              AND e.status = 'confirmed'
              AND e.enrolled_on <= (o.starts_at AT TIME ZONE ctr.timezone)::date
              AND (e.ended_on IS NULL OR
                   e.ended_on >= (o.starts_at AT TIME ZONE ctr.timezone)::date)
           ) AS confirmed_enrollments,
           (SELECT count(*) FROM makeups m
            WHERE m.center_id = o.center_id
              AND m.makeup_occurrence_id = o.id AND m.status = 'booked'
           ) AS confirmed_makeups
    FROM class_occurrences o
    JOIN classes c ON c.center_id = o.center_id AND c.id = o.class_id
    JOIN center_settings ctr ON ctr.id = o.center_id
) counts;

-- App passes the center of the authenticated staff member, never an
-- unchecked center supplied by a browser. This does not replace TD-5 auth.
CREATE FUNCTION get_occurrence_availability(
    p_center_id UUID, p_occurrence_id UUID DEFAULT NULL
) RETURNS SETOF occurrence_availability
LANGUAGE sql STABLE SECURITY INVOKER AS $$
    SELECT * FROM occurrence_availability
    WHERE center_id = p_center_id
      AND (p_occurrence_id IS NULL OR occurrence_id = p_occurrence_id)
    ORDER BY starts_at, occurrence_id;
$$;
COMMIT;
