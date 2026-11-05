-- Run after 001, one TD-8 migration, and 003. No fixtures persist.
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
CREATE FUNCTION pg_temp.td9_expect(label TEXT, ok BOOLEAN) RETURNS VOID
LANGUAGE plpgsql AS $$
BEGIN
    IF ok IS DISTINCT FROM TRUE THEN RAISE EXCEPTION 'FAIL %',label; END IF;
    RAISE NOTICE 'PASS %',label;
END $$;
CREATE FUNCTION pg_temp.td9_submit(
    phone TEXT DEFAULT '71123456', email TEXT DEFAULT '',
    occurrence UUID DEFAULT md5('td9-open-occ')::uuid,
    amount NUMERIC DEFAULT 100.50, currency TEXT DEFAULT 'USD',
    first_name TEXT DEFAULT 'New', last_name TEXT DEFAULT 'Student',
    parent TEXT DEFAULT 'Parent Example', language TEXT DEFAULT 'en'
) RETURNS UUID LANGUAGE sql VOLATILE AS $$
    SELECT create_student_enrollment(md5('td9-center-a')::uuid,occurrence,
        first_name,last_name,parent,phone,email,amount,currency,language);
$$;
CREATE FUNCTION pg_temp.td9_reject(label TEXT, statement TEXT, field TEXT)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE
    before_counts BIGINT[];
    after_counts BIGINT[];
    rejected BOOLEAN := FALSE;
    error_field TEXT;
BEGIN
    SELECT ARRAY[(SELECT count(*) FROM families),(SELECT count(*) FROM students),
                 (SELECT count(*) FROM enrollments)] INTO before_counts;
    BEGIN
        EXECUTE statement;
    EXCEPTION WHEN check_violation THEN
        GET STACKED DIAGNOSTICS error_field=COLUMN_NAME;
        rejected := TRUE;
    END;
    PERFORM pg_temp.td9_expect(label || ': rejected with named field',rejected AND error_field=field);
    SELECT ARRAY[(SELECT count(*) FROM families),(SELECT count(*) FROM students),
                 (SELECT count(*) FROM enrollments)] INTO after_counts;
    PERFORM pg_temp.td9_expect(label || ': no partial records',before_counts=after_counts);
END $$;

DO $$
DECLARE
    v_saved_id UUID;
    a UUID := md5('td9-center-a')::uuid;
    n BIGINT;
BEGIN
    PERFORM pg_temp.td9_expect('AC1: initially one place',
        (SELECT available_places=1 FROM get_occurrence_availability(a,md5('td9-occ')::uuid)));
    SELECT count(*) INTO n FROM enrollments;
    v_saved_id:=pg_temp.td9_submit(occurrence=>md5('td9-occ')::uuid);
    PERFORM pg_temp.td9_expect('AC1: exactly one enrollment created',(SELECT count(*)=n+1 FROM enrollments));
    PERFORM pg_temp.td9_expect('AC1: student, parent, class, schedule, exact fee linked',EXISTS(
        SELECT 1 FROM enrollments en
        JOIN students s ON s.center_id=en.center_id AND s.id=en.student_id
        JOIN families f ON f.center_id=s.center_id AND f.id=s.family_id
        JOIN classes c ON c.center_id=en.center_id AND c.id=en.class_id
        WHERE en.id=v_saved_id AND en.center_id=a AND en.status='confirmed'
          AND s.first_name='New' AND s.last_name='Student'
          AND f.parent_name='Parent Example' AND f.phone='71123456'
          AND c.id=md5('td9-class')::uuid AND c.weekday=4
          AND c.start_time='16:00'::time AND c.end_time='17:00'::time
          AND en.tuition_amount=100.50 AND en.tuition_currency='USD'
          AND en.enrolled_on='2026-11-05'::date));
    PERFORM pg_temp.td9_expect('AC1: availability becomes zero',
        (SELECT available_places=0 FROM get_occurrence_availability(a,md5('td9-occ')::uuid)));
END $$;
SELECT pg_temp.td9_reject('AC2 missing parent contact',
    $q$SELECT pg_temp.td9_submit(phone=>'   ',email=>'')$q$,'parent_contact');
SELECT pg_temp.td9_reject('AC2 null parent contact',
    $q$SELECT pg_temp.td9_submit(phone=>NULL,email=>NULL)$q$,'parent_contact');
SELECT pg_temp.td9_reject('Full class',
    $q$SELECT pg_temp.td9_submit(occurrence=>md5('td9-occ')::uuid)$q$,'occurrence_id');
SELECT pg_temp.td9_reject('Cross-center session',
    $q$SELECT pg_temp.td9_submit(occurrence=>md5('td9-other-occ')::uuid)$q$,'occurrence_id');
SELECT pg_temp.td9_reject('Missing session',
    $q$SELECT pg_temp.td9_submit(occurrence=>NULL)$q$,'occurrence_id');
SELECT pg_temp.td9_reject('Student name required',
    $q$SELECT pg_temp.td9_submit(first_name=>'  ')$q$,'first_name');
SELECT pg_temp.td9_reject('Student last name required',
    $q$SELECT pg_temp.td9_submit(last_name=>NULL)$q$,'last_name');
SELECT pg_temp.td9_reject('Parent name required',
    $q$SELECT pg_temp.td9_submit(parent=>'')$q$,'parent_name');
SELECT pg_temp.td9_reject('Zero fee',
    $q$SELECT pg_temp.td9_submit(amount=>0)$q$,'tuition_amount');
SELECT pg_temp.td9_reject('Negative fee',
    $q$SELECT pg_temp.td9_submit(amount=>-1)$q$,'tuition_amount');
SELECT pg_temp.td9_reject('USD extra decimals',
    $q$SELECT pg_temp.td9_submit(amount=>10.505)$q$,'tuition_amount');
SELECT pg_temp.td9_reject('LBP decimals',
    $q$SELECT pg_temp.td9_submit(amount=>1000.5,currency=>'LBP')$q$,'tuition_amount');
SELECT pg_temp.td9_reject('Invalid currency',
    $q$SELECT pg_temp.td9_submit(currency=>'EUR')$q$,'currency');
SELECT pg_temp.td9_reject('Non-finite amount',
    $q$SELECT pg_temp.td9_submit(amount=>'NaN'::numeric)$q$,'tuition_amount');
SELECT pg_temp.td9_reject('Invalid language',
    $q$SELECT pg_temp.td9_submit(language=>'xx')$q$,'language');

-- Force an error on the LAST insert to prove the earlier family/student roll back.
CREATE FUNCTION pg_temp.td9_force_error() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.tuition_amount=123 THEN
        RAISE EXCEPTION 'Test failure on final insert' USING ERRCODE='23514', COLUMN='tuition_amount';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER td9_test_failure BEFORE INSERT ON enrollments
FOR EACH ROW EXECUTE FUNCTION pg_temp.td9_force_error();
SELECT pg_temp.td9_reject('Atomic rollback on final insert failure',
    $q$SELECT pg_temp.td9_submit(amount=>123)$q$,'tuition_amount');
DROP TRIGGER td9_test_failure ON enrollments;

DO $$
DECLARE v_saved_id UUID;
BEGIN
    v_saved_id:=pg_temp.td9_submit(phone=>'',email=>'parent@example.test',currency=>'LBP',amount=>9000000,language=>'ar');
    PERFORM pg_temp.td9_expect('Email-only contact and exact LBP accepted',EXISTS(
        SELECT 1 FROM enrollments en
        JOIN students s ON s.id=en.student_id
        JOIN families f ON f.id=s.family_id
        WHERE en.id=v_saved_id AND en.tuition_amount=9000000 AND en.tuition_currency='LBP'
          AND f.phone IS NULL AND f.email='parent@example.test' AND f.preferred_language='ar'));
END $$;
UPDATE class_occurrences SET status='cancelled' WHERE id=md5('td9-open-occ')::uuid;
SELECT pg_temp.td9_reject('Cancelled session',
    $q$SELECT pg_temp.td9_submit()$q$,'occurrence_id');
UPDATE class_occurrences SET status='held' WHERE id=md5('td9-open-occ')::uuid;
SELECT pg_temp.td9_reject('Held session',
    $q$SELECT pg_temp.td9_submit()$q$,'occurrence_id');
ROLLBACK;
