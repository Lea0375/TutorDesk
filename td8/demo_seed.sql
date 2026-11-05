-- OPTIONAL: synthetic demo records only. Run once in a local database.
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
COMMIT;
