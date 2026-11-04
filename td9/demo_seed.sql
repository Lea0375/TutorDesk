-- OPTIONAL synthetic local demo data. Load once, not in production.
BEGIN;
DO $$
DECLARE
    a UUID := md5('td9-center-a')::uuid;
    b UUID := md5('td9-center-b')::uuid;
BEGIN
    INSERT INTO centers (id,name) VALUES (a,'TD-9 Demo Center'),(b,'TD-9 Other Center');
    INSERT INTO families (id,center_id,parent_name,phone) VALUES
        (md5('td9-family')::uuid,a,'Existing Demo Parent','70000000');
    INSERT INTO students (id,center_id,family_id,first_name,last_name)
    SELECT md5('td9-student-'||n)::uuid,a,md5('td9-family')::uuid,'Existing '||n,'Student'
    FROM generate_series(1,19) n;
    INSERT INTO classes (id,center_id,name,max_enrollment,weekday,start_time,end_time,start_date)
    VALUES (md5('td9-class')::uuid,a,'Math — 19 of 20 enrolled',20,4,'16:00','17:00','2026-10-01'),
           (md5('td9-open-class')::uuid,a,'Physics — open',20,4,'17:00','18:00','2026-10-01'),
           (md5('td9-other-class')::uuid,b,'Other center',20,4,'17:00','18:00','2026-10-01');
    INSERT INTO class_occurrences (id,center_id,class_id,starts_at,ends_at)
    VALUES (md5('td9-occ')::uuid,a,md5('td9-class')::uuid,'2026-11-05 16:00+02','2026-11-05 17:00+02'),
           (md5('td9-open-occ')::uuid,a,md5('td9-open-class')::uuid,'2026-11-05 17:00+02','2026-11-05 18:00+02'),
           (md5('td9-other-occ')::uuid,b,md5('td9-other-class')::uuid,'2026-11-05 17:00+02','2026-11-05 18:00+02');
    INSERT INTO enrollments (center_id,class_id,student_id,tuition_currency,tuition_amount,enrolled_on)
    SELECT a,md5('td9-class')::uuid,md5('td9-student-'||n)::uuid,'USD',100,'2026-10-01'
    FROM generate_series(1,19) n;
END $$;
COMMIT;
