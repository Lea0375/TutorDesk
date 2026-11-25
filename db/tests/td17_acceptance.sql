BEGIN;
DO $$
DECLARE
    ctr UUID:=gen_random_uuid(); other UUID:=gen_random_uuid(); target UUID:=gen_random_uuid(); occ UUID:=gen_random_uuid();
    sub UUID:=gen_random_uuid(); cls_sub UUID:=gen_random_uuid(); first_id UUID; second_id UUID; r RECORD; result JSONB;
    form JSONB:='{"name":"Recovered Math","subject":"Math","level":"Grade 9","max_enrollment":"20","weekday":"1","start_time":"16:00","end_time":"17:00","start_date":"2027-01-01"}';
BEGIN
    INSERT INTO centers(id,name) VALUES(ctr,'TD17 test'),(other,'Other');
    INSERT INTO classes(id,center_id,name,max_enrollment,weekday,start_time,end_time,start_date)
    VALUES(target,ctr,'One seat',1,1,'16:00','17:00',CURRENT_DATE);
    INSERT INTO class_occurrences(id,center_id,class_id,starts_at,ends_at)
    VALUES(occ,ctr,target,now()+interval '2 days',now()+interval '2 days 1 hour');
    -- The original response is discarded. Recovery relies on durable DB data.
    PERFORM td17_create_enrollment(ctr,sub,occ,'Karim','Test','Maya','71111111','',100,'USD','en');
    SELECT * INTO r FROM td17_reconcile_submission(ctr,'enrollment',sub);
    IF r.state<>'saved' OR r.record_id IS NULL THEN RAISE EXCEPTION 'FAIL TC1.4 recovery'; END IF;
    first_id:=r.record_id;
    -- Last seat is now full. The same submission must still return its original record.
    second_id:=td17_create_enrollment(ctr,sub,occ,'Karim','Test','Maya','71111111','',100,'USD','en');
    IF second_id<>first_id OR (SELECT count(*) FROM enrollments WHERE center_id=ctr)<>1
        OR (SELECT count(*) FROM students WHERE center_id=ctr)<>1
        OR (SELECT count(*) FROM families WHERE center_id=ctr)<>1 THEN RAISE EXCEPTION 'FAIL TC1.4 duplicate'; END IF;
    SELECT * INTO r FROM td17_reconcile_submission(other,'enrollment',sub);
    IF r.state<>'retry' OR r.record_id IS NOT NULL THEN RAISE EXCEPTION 'FAIL center isolation'; END IF;
    SELECT * INTO r FROM td17_reconcile_submission(ctr,'class',cls_sub);
    IF r.state<>'retry' THEN RAISE EXCEPTION 'FAIL TC2.4 unsaved'; END IF;
    result:=td17_create_class(ctr,cls_sub,form);
    first_id:=(result->'class'->>'id')::UUID;
    SELECT * INTO r FROM td17_reconcile_submission(ctr,'class',cls_sub);
    IF r.state<>'saved' OR r.record_id<>first_id THEN RAISE EXCEPTION 'FAIL TC2.4 saved'; END IF;
    result:=td17_create_class(ctr,cls_sub,form);
    IF (result->>'created')::BOOLEAN OR (result->'class'->>'id')::UUID<>first_id
        OR (SELECT count(*) FROM classes WHERE center_id=ctr AND submission_id=cls_sub)<>1
        THEN RAISE EXCEPTION 'FAIL TC2.4 duplicate'; END IF;
END $$;
SELECT 'TD17_SQL_PASSED' AS result;
ROLLBACK;
