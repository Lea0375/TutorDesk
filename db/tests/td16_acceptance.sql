-- TD-16 acceptance checks. Fixtures are rolled back.
BEGIN;
DO $$
DECLARE
    ctr UUID:=gen_random_uuid(); other UUID:=gen_random_uuid(); fam UUID:=gen_random_uuid();
    src UUID:=gen_random_uuid(); dest UUID:=gen_random_uuid(); old_occ UUID:=gen_random_uuid(); next_occ UUID:=gen_random_uuid();
    s1 UUID:=gen_random_uuid(); s2 UUID:=gen_random_uuid(); a1 UUID:=gen_random_uuid(); a2 UUID:=gen_random_uuid();
    r RECORD; first_id UUID; pending_id UUID; n BIGINT; denied BOOLEAN;
BEGIN
    INSERT INTO centers(id,name) VALUES(ctr,'TD16 tests'),(other,'Other');
    INSERT INTO families(id,center_id,parent_name,phone) VALUES(fam,ctr,'Maya','71111111');
    INSERT INTO students(id,center_id,family_id,first_name,last_name) VALUES(s1,ctr,fam,'One','Test'),(s2,ctr,fam,'Two','Test');
    INSERT INTO classes(id,center_id,name,subject,level,max_enrollment,weekday,start_time,end_time,start_date)
    VALUES(src,ctr,'Source',' Math ','Grade 9',2,1,'10:00','11:00',CURRENT_DATE-7),
          (dest,ctr,'Destination','math',' grade 9 ',1,1,'10:00','11:00',CURRENT_DATE-7);
    INSERT INTO class_occurrences(id,center_id,class_id,starts_at,ends_at)
    VALUES(old_occ,ctr,src,now()-interval '2 days',now()-interval '2 days'+interval '1 hour'),
          (next_occ,ctr,dest,now()+interval '2 days',now()+interval '2 days 1 hour');
    INSERT INTO attendance(id,center_id,occurrence_id,student_id,status)
    VALUES(a1,ctr,old_occ,s1,'absent'),(a2,ctr,old_occ,s2,'absent');
    SELECT count(*) INTO n FROM td16_makeup_candidates(ctr,a1);
    IF n<>1 THEN RAISE EXCEPTION 'FAIL normalized compatibility'; END IF;
    SELECT * INTO r FROM td16_book_makeup(ctr,a1,next_occ);
    IF r.outcome<>'booked' THEN RAISE EXCEPTION 'FAIL TC-3.1 booking'; END IF;
    first_id:=r.makeup_id;
    IF NOT EXISTS(SELECT 1 FROM makeups WHERE id=first_id AND missed_attendance_id=a1 AND student_id=s1 AND makeup_occurrence_id=next_occ AND status='booked')
        THEN RAISE EXCEPTION 'FAIL TC-3.1 linked history'; END IF;
    IF (SELECT available_places FROM get_occurrence_availability(ctr,next_occ))<>0 THEN RAISE EXCEPTION 'FAIL reserved seat'; END IF;
    SELECT * INTO r FROM td16_book_makeup(ctr,a2,next_occ);
    IF r.outcome<>'pending' THEN RAISE EXCEPTION 'FAIL TC-3.3 pending'; END IF;
    pending_id:=r.makeup_id;
    IF NOT EXISTS(SELECT 1 FROM makeups WHERE id=pending_id AND status='pending' AND makeup_occurrence_id IS NULL)
        THEN RAISE EXCEPTION 'FAIL TC-3.3 no seat reserved'; END IF;
    SELECT * INTO r FROM td16_book_makeup(ctr,a1,gen_random_uuid());
    IF r.outcome<>'existing' OR r.makeup_id<>first_id THEN RAISE EXCEPTION 'FAIL TC-3.4 existing'; END IF;
    IF (SELECT count(*) FROM makeups WHERE missed_attendance_id=a1)<>1 THEN RAISE EXCEPTION 'FAIL duplicate'; END IF;
    UPDATE makeups SET status='cancelled' WHERE id=first_id;
    SELECT * INTO r FROM td16_book_makeup(ctr,a2,next_occ);
    IF r.outcome<>'booked' OR r.makeup_id<>pending_id THEN RAISE EXCEPTION 'FAIL promote pending'; END IF;
    UPDATE makeups SET status='completed' WHERE id=pending_id;
    SELECT * INTO r FROM td16_book_makeup(ctr,a2,next_occ);
    IF r.outcome<>'existing' OR r.makeup_id<>pending_id THEN RAISE EXCEPTION 'FAIL completed entitlement'; END IF;
    UPDATE classes SET subject='Physics' WHERE id=dest;
    denied:=FALSE;
    BEGIN PERFORM td16_book_makeup(ctr,a1,next_occ);
    EXCEPTION WHEN invalid_parameter_value THEN denied:=TRUE; END;
    IF NOT denied THEN RAISE EXCEPTION 'FAIL incompatible target'; END IF;
    denied:=FALSE;
    BEGIN PERFORM td16_book_makeup(other,a1,next_occ);
    EXCEPTION WHEN no_data_found THEN denied:=TRUE; END;
    IF NOT denied THEN RAISE EXCEPTION 'FAIL other center absence'; END IF;
    denied:=FALSE;
    BEGIN PERFORM td16_book_makeup(ctr,a1,gen_random_uuid());
    EXCEPTION WHEN no_data_found THEN denied:=TRUE; END;
    IF NOT denied THEN RAISE EXCEPTION 'FAIL missing destination'; END IF;
    RAISE NOTICE 'PASS TD16 TC-3.1 TC-3.3 TC-3.4 compatibility, pending promotion, consumed entitlement and center isolation';
END $$;
ROLLBACK;
