-- Run after migrations 001 and 002. Fixtures roll back; no demo data is retained.
BEGIN;
DO $$
DECLARE
    a UUID := md5('td8-center-a')::uuid;
    b UUID := md5('td8-center-b')::uuid;
BEGIN
    INSERT INTO centers (id,name) VALUES (a,'TD-8 Demo Center'),(b,'TD-8 Other Center');
    INSERT INTO families (id,center_id,parent_name) VALUES
        (md5('td8-family')::uuid,a,'Demo Parent');
    INSERT INTO students (id,center_id,family_id,first_name,last_name)
        SELECT md5('td8-student-' || n)::uuid,a,md5('td8-family')::uuid,
               'Student ' || n,'Demo' FROM generate_series(1,24) n;
    INSERT INTO classes (id,center_id,name,max_enrollment,weekday,start_time,end_time,start_date)
    VALUES (md5('td8-class')::uuid,a,'Math — TD-8 example',20,4,'16:00','17:00','2026-10-01'),
           (md5('td8-source-class')::uuid,a,'Source class',20,4,'14:00','15:00','2026-10-01'),
           (md5('td8-other-class')::uuid,b,'Other center class',10,4,'16:00','17:00','2026-10-01');
    INSERT INTO class_occurrences (id,center_id,class_id,starts_at,ends_at)
    VALUES (md5('td8-occ-1')::uuid,a,md5('td8-class')::uuid,'2026-11-05 16:00+02','2026-11-05 17:00+02'),
           (md5('td8-occ-2')::uuid,a,md5('td8-class')::uuid,'2026-11-12 16:00+02','2026-11-12 17:00+02'),
           (md5('td8-source-occ')::uuid,a,md5('td8-source-class')::uuid,'2026-10-29 14:00+02','2026-10-29 15:00+02'),
           (md5('td8-other-occ')::uuid,b,md5('td8-other-class')::uuid,'2026-11-05 16:00+02','2026-11-05 17:00+02');
    INSERT INTO enrollments (id,center_id,class_id,student_id,tuition_currency,tuition_amount,enrolled_on)
    SELECT md5('td8-enrollment-' || n)::uuid,a,md5('td8-class')::uuid,
           md5('td8-student-' || n)::uuid,'USD',100,'2026-10-01'
    FROM generate_series(1,18) n;
    INSERT INTO attendance (id,center_id,occurrence_id,student_id,status)
    SELECT md5('td8-absence-' || n)::uuid,a,md5('td8-source-occ')::uuid,
           md5('td8-student-' || n)::uuid,'absent' FROM generate_series(19,21) n;
END $$;
CREATE FUNCTION pg_temp.td8_expect(label TEXT, got BIGINT, want BIGINT)
RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN
        RAISE EXCEPTION 'FAIL %: got %, expected %',label,got,want;
    END IF;
    RAISE NOTICE 'PASS %',label;
END $$;
DO $$
DECLARE
    a UUID := md5('td8-center-a')::uuid;
    b UUID := md5('td8-center-b')::uuid;
    o UUID := md5('td8-occ-1')::uuid;
BEGIN
    PERFORM pg_temp.td8_expect('AC1: capacity 20 minus 18 enrollments = 2',
        (SELECT available_places FROM get_occurrence_availability(a,o)),2);
    INSERT INTO makeups (id,center_id,student_id,missed_attendance_id,makeup_occurrence_id,status)
    VALUES (md5('td8-makeup-19')::uuid,a,md5('td8-student-19')::uuid,
        md5('td8-absence-19')::uuid,o,'booked');
    PERFORM pg_temp.td8_expect('AC2: one booked makeup leaves 1',
        (SELECT available_places FROM get_occurrence_availability(a,o)),1);
    PERFORM pg_temp.td8_expect('Other session unchanged',
        (SELECT available_places FROM get_occurrence_availability(a,md5('td8-occ-2')::uuid)),2);
    INSERT INTO makeups (id,center_id,student_id,missed_attendance_id,makeup_occurrence_id,status)
    SELECT md5('td8-makeup-' || n)::uuid,a,md5('td8-student-' || n)::uuid,
           md5('td8-absence-' || n)::uuid,o,
           CASE WHEN n=20 THEN 'pending'::makeup_status ELSE 'cancelled'::makeup_status END
    FROM generate_series(20,21) n;
    PERFORM pg_temp.td8_expect('Pending/cancelled makeups ignored; no join multiplication',
        (SELECT confirmed_bookings FROM get_occurrence_availability(a,o)),19);
    UPDATE makeups SET status='booked' WHERE id=md5('td8-makeup-20')::uuid;
    PERFORM pg_temp.td8_expect('Full session has zero available',
        (SELECT available_places FROM get_occurrence_availability(a,o)),0);
    PERFORM pg_temp.td8_expect('Full flag',
        (SELECT is_full::int FROM get_occurrence_availability(a,o)),1);
    UPDATE makeups SET status='booked' WHERE id=md5('td8-makeup-21')::uuid;
    PERFORM pg_temp.td8_expect('Overbooked data never displays negative availability',
        (SELECT available_places FROM get_occurrence_availability(a,o)),0);
    PERFORM pg_temp.td8_expect('Overbooked flag',
        (SELECT is_overbooked::int FROM get_occurrence_availability(a,o)),1);
    UPDATE makeups SET status='cancelled' WHERE center_id=a;
    PERFORM pg_temp.td8_expect('Cancelling booked makeups restores seats',
        (SELECT available_places FROM get_occurrence_availability(a,o)),2);
    UPDATE enrollments SET status='withdrawn' WHERE id=md5('td8-enrollment-18')::uuid;
    UPDATE enrollments SET status='completed' WHERE id=md5('td8-enrollment-17')::uuid;
    PERFORM pg_temp.td8_expect('Withdrawn/completed enrollments ignored',
        (SELECT confirmed_enrollments FROM get_occurrence_availability(a,o)),16);
    UPDATE enrollments SET enrolled_on='2026-11-06' WHERE id=md5('td8-enrollment-16')::uuid;
    UPDATE enrollments SET ended_on='2026-11-04' WHERE id=md5('td8-enrollment-15')::uuid;
    PERFORM pg_temp.td8_expect('Enrollments outside session date ignored',
        (SELECT confirmed_enrollments FROM get_occurrence_availability(a,o)),14);
    UPDATE enrollments SET enrolled_on='2026-11-05',ended_on='2026-11-05'
        WHERE id=md5('td8-enrollment-16')::uuid;
    PERFORM pg_temp.td8_expect('Enrollment start/end dates inclusive',
        (SELECT confirmed_enrollments FROM get_occurrence_availability(a,o)),15);
    -- 22:30 UTC Nov 4 is Nov 5 in Beirut.
    UPDATE class_occurrences SET starts_at='2026-11-04 22:30+00',ends_at='2026-11-04 23:30+00' WHERE id=o;
    PERFORM pg_temp.td8_expect('Session date uses center timezone, not server timezone',
        (SELECT confirmed_enrollments FROM get_occurrence_availability(a,o)),15);
    PERFORM pg_temp.td8_expect('Wrong center cannot retrieve occurrence',
        (SELECT count(*) FROM get_occurrence_availability(b,o)),0);
    PERFORM pg_temp.td8_expect('Missing occurrence returns no rows',
        (SELECT count(*) FROM get_occurrence_availability(a,md5('td8-missing')::uuid)),0);
    PERFORM pg_temp.td8_expect('No center returns no rows',
        (SELECT count(*) FROM get_occurrence_availability(NULL)),0);
    PERFORM pg_temp.td8_expect('Center list contains only its sessions',
        (SELECT count(*) FROM get_occurrence_availability(a) WHERE center_id<>a),0);
    PERFORM pg_temp.td8_expect('Empty class has all seats',
        (SELECT available_places FROM get_occurrence_availability(b)),10);
    UPDATE class_occurrences SET status='cancelled' WHERE id=o;
    PERFORM pg_temp.td8_expect('Cancelled status retained for display',
        (SELECT (status='cancelled')::int FROM get_occurrence_availability(a,o)),1);
END $$;
ROLLBACK;
