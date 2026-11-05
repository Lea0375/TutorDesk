-- Sequential TD-10 checks after migration 004. All fixtures roll back.
BEGIN;
DO $$
DECLARE a UUID:=md5('td10-sql-center')::uuid;
BEGIN
    INSERT INTO centers(id,name) VALUES (a,'TD-10 isolated test');
    INSERT INTO families(id,center_id,parent_name,phone)
    VALUES(md5('td10-sql-family')::uuid,a,'Demo Parent','71111111');
    INSERT INTO students(id,center_id,family_id,first_name,last_name)
    SELECT md5('td10-sql-student-'||n)::uuid,a,md5('td10-sql-family')::uuid,'Student '||n,'Test'
    FROM generate_series(1,22) n;
    INSERT INTO classes(id,center_id,name,max_enrollment,weekday,start_time,end_time,start_date)
    VALUES(md5('td10-sql-class')::uuid,a,'Target',20,4,'16:00','17:00','2026-10-01'),
          (md5('td10-sql-source')::uuid,a,'Source',20,4,'14:00','15:00','2026-10-01');
    INSERT INTO class_occurrences(id,center_id,class_id,starts_at,ends_at)
    VALUES(md5('td10-sql-occ')::uuid,a,md5('td10-sql-class')::uuid,'2026-11-05 16:00+02','2026-11-05 17:00+02'),
          (md5('td10-sql-future')::uuid,a,md5('td10-sql-class')::uuid,'2026-11-12 16:00+02','2026-11-12 17:00+02'),
          (md5('td10-sql-source-occ')::uuid,a,md5('td10-sql-source')::uuid,'2026-10-29 14:00+02','2026-10-29 15:00+02');
    INSERT INTO enrollments(center_id,class_id,student_id,tuition_amount,tuition_currency,enrolled_on)
    SELECT a,md5('td10-sql-class')::uuid,md5('td10-sql-student-'||n)::uuid,100,'USD','2026-10-01'
    FROM generate_series(1,18) n;
    INSERT INTO attendance(id,center_id,occurrence_id,student_id,status)
    SELECT md5('td10-sql-absence-'||n)::uuid,a,md5('td10-sql-source-occ')::uuid,
           md5('td10-sql-student-'||n)::uuid,'absent' FROM generate_series(19,21) n;
END $$;
CREATE FUNCTION pg_temp.td10_expect(label TEXT, ok BOOLEAN) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF ok IS DISTINCT FROM TRUE THEN RAISE EXCEPTION 'FAIL %',label; END IF;
    RAISE NOTICE 'PASS %',label;
END $$;
CREATE FUNCTION pg_temp.td10_reject(label TEXT, stmt TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE rejected BOOLEAN:=FALSE; con TEXT;
BEGIN
    BEGIN EXECUTE stmt;
    EXCEPTION WHEN check_violation THEN
        GET STACKED DIAGNOSTICS con=CONSTRAINT_NAME;
        rejected:=(con='td10_capacity_limit');
    END;
    PERFORM pg_temp.td10_expect(label,rejected);
END $$;
SELECT pg_temp.td10_reject('AC2: 18 bookings prevent capacity reduction to 17',
    $q$UPDATE classes SET max_enrollment=17 WHERE id=md5('td10-sql-class')::uuid$q$);
SELECT pg_temp.td10_expect('AC2: capacity stays 20',
    (SELECT max_enrollment=20 FROM classes WHERE id=md5('td10-sql-class')::uuid));

UPDATE classes SET max_enrollment=18 WHERE id=md5('td10-sql-class')::uuid;
SELECT pg_temp.td10_expect('Capacity can equal current bookings',
    (SELECT max_enrollment=18 FROM classes WHERE id=md5('td10-sql-class')::uuid));
SELECT pg_temp.td10_reject('Booked makeup cannot enter full occurrence',
    $q$INSERT INTO makeups(center_id,student_id,missed_attendance_id,makeup_occurrence_id,status)
       VALUES(md5('td10-sql-center')::uuid,md5('td10-sql-student-19')::uuid,
       md5('td10-sql-absence-19')::uuid,md5('td10-sql-occ')::uuid,'booked')$q$);
SELECT pg_temp.td10_expect('Rejected makeup leaves no record',
    (SELECT count(*)=0 FROM makeups WHERE center_id=md5('td10-sql-center')::uuid));

UPDATE classes SET max_enrollment=19 WHERE id=md5('td10-sql-class')::uuid;
INSERT INTO makeups(id,center_id,student_id,missed_attendance_id,makeup_occurrence_id,status)
VALUES(md5('td10-sql-makeup-19')::uuid,md5('td10-sql-center')::uuid,md5('td10-sql-student-19')::uuid,
       md5('td10-sql-absence-19')::uuid,md5('td10-sql-occ')::uuid,'booked');
SELECT pg_temp.td10_reject('Capacity decrease includes booked makeups',
    $q$UPDATE classes SET max_enrollment=18 WHERE id=md5('td10-sql-class')::uuid$q$);
INSERT INTO makeups(id,center_id,student_id,missed_attendance_id,makeup_occurrence_id,status)
VALUES(md5('td10-sql-makeup-20')::uuid,md5('td10-sql-center')::uuid,md5('td10-sql-student-20')::uuid,
       md5('td10-sql-absence-20')::uuid,md5('td10-sql-occ')::uuid,'pending');
SELECT pg_temp.td10_reject('Pending to booked rechecks capacity',
    $q$UPDATE makeups SET status='booked' WHERE id=md5('td10-sql-makeup-20')::uuid$q$);
SELECT pg_temp.td10_expect('Failed update leaves makeup pending',
    (SELECT status='pending' FROM makeups WHERE id=md5('td10-sql-makeup-20')::uuid));
UPDATE makeups SET status='cancelled' WHERE id=md5('td10-sql-makeup-19')::uuid;
UPDATE makeups SET status='booked' WHERE id=md5('td10-sql-makeup-20')::uuid;
SELECT pg_temp.td10_expect('Cancellation frees a seat for another makeup',
    (SELECT available_places=0 FROM get_occurrence_availability(md5('td10-sql-center')::uuid,md5('td10-sql-occ')::uuid)));

UPDATE classes SET max_enrollment=20 WHERE id=md5('td10-sql-class')::uuid;
SELECT create_student_enrollment(md5('td10-sql-center')::uuid,md5('td10-sql-occ')::uuid,
    'New','Student','Parent','71222222','',100,'USD','en');
SELECT pg_temp.td10_expect('TD-9 works with guard and counts existing makeup',
    (SELECT available_places=0 FROM get_occurrence_availability(md5('td10-sql-center')::uuid,md5('td10-sql-occ')::uuid)));

-- A later session has a makeup: a class enrollment must not overbook it.
INSERT INTO makeups(id,center_id,student_id,missed_attendance_id,makeup_occurrence_id,status)
VALUES(md5('td10-sql-future-makeup')::uuid,md5('td10-sql-center')::uuid,md5('td10-sql-student-19')::uuid,
       md5('td10-sql-absence-19')::uuid,md5('td10-sql-future')::uuid,'booked');
UPDATE makeups SET status='cancelled' WHERE id=md5('td10-sql-makeup-20')::uuid;
SELECT pg_temp.td10_reject('Class enrollment checks later sessions too',
    $q$SELECT create_student_enrollment(md5('td10-sql-center')::uuid,md5('td10-sql-occ')::uuid,
        'Blocked','Student','Parent','71333333','',100,'USD','en')$q$);
SELECT pg_temp.td10_expect('Rejected TD-9 save rolls back student and parent',
    NOT EXISTS(SELECT 1 FROM students WHERE center_id=md5('td10-sql-center')::uuid AND first_name='Blocked')
    AND NOT EXISTS(SELECT 1 FROM families WHERE center_id=md5('td10-sql-center')::uuid AND phone='71333333'));
SELECT pg_temp.td10_expect('Failed enrollment leaves availability unchanged',
    (SELECT available_places=1 FROM get_occurrence_availability(md5('td10-sql-center')::uuid,md5('td10-sql-occ')::uuid)));

-- Direct inserts and bulk operations are guarded, not merely the form.
SELECT pg_temp.td10_reject('Direct INSERT cannot bypass later-session guard',
    $q$INSERT INTO enrollments(center_id,class_id,student_id,tuition_amount,tuition_currency,enrolled_on)
       VALUES(md5('td10-sql-center')::uuid,md5('td10-sql-class')::uuid,
       md5('td10-sql-student-22')::uuid,100,'USD','2026-10-01')$q$);
SELECT pg_temp.td10_expect('Confirmed roster unchanged after rejected insert',
    (SELECT count(*)=19 FROM enrollments WHERE class_id=md5('td10-sql-class')::uuid AND status='confirmed'));
ROLLBACK;
