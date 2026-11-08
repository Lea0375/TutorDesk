-- TD-4 database constraints and role/session versioning. All data rolls back.
BEGIN;
CREATE FUNCTION pg_temp.td4_expect(label TEXT, ok BOOLEAN) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF ok IS DISTINCT FROM TRUE THEN RAISE EXCEPTION 'FAIL %',label; END IF;
    RAISE NOTICE 'PASS %',label;
END $$;
DO $$
DECLARE
    a UUID:=gen_random_uuid(); b UUID:=gen_random_uuid(); u UUID:=gen_random_uuid(); other_staff UUID:=gen_random_uuid();
    rejected BOOLEAN:=FALSE;
BEGIN
    INSERT INTO centers(id,name) VALUES(a,'TD-4 A'),(b,'TD-4 B');
    INSERT INTO staff(id,center_id,full_name,email,role,access_role)
    VALUES(u,a,'Test Staff','td4@test.example','staff','attendance_staff');
    INSERT INTO staff_credentials(center_id,staff_id,login_name,password_hash)
    VALUES(a,u,'test.'||u::text,'scrypt:test-only-not-a-real-password-hash');
    INSERT INTO staff_sessions(center_id,staff_id,token_hash,auth_version,expires_at)
    VALUES(a,u,repeat('a',64),1,now()+interval '8 hours');
    UPDATE staff SET access_role='billing_staff' WHERE center_id=a AND id=u;
    PERFORM pg_temp.td4_expect('Role persists and session version changes',
        (SELECT access_role='billing_staff' AND auth_version=2 AND role='staff' FROM staff WHERE id=u));
    PERFORM pg_temp.td4_expect('Old session version no longer matches',
        (SELECT se.auth_version<>st.auth_version FROM staff_sessions se
         JOIN staff st ON st.center_id=se.center_id AND st.id=se.staff_id WHERE st.id=u));
    UPDATE staff SET full_name='Renamed' WHERE id=u;
    PERFORM pg_temp.td4_expect('Unrelated name change does not invalidate session again',
        (SELECT auth_version=2 FROM staff WHERE id=u));
    INSERT INTO staff(id,center_id,full_name,email,role) VALUES(other_staff,a,'Other Staff','other@test.example','staff');
    BEGIN
        INSERT INTO staff_credentials(center_id,staff_id,login_name,password_hash)
        VALUES(b,other_staff,'other.'||u::text,'scrypt:test-only-not-a-real-password-hash');
    EXCEPTION WHEN foreign_key_violation THEN rejected:=TRUE;
    END;
    PERFORM pg_temp.td4_expect('Mismatched-center credential rejected',rejected);
    rejected:=FALSE;
    BEGIN
        UPDATE staff SET access_role='invalid' WHERE id=u;
    EXCEPTION WHEN check_violation THEN rejected:=TRUE;
    END;
    PERFORM pg_temp.td4_expect('Unknown role rejected',rejected);
    UPDATE staff SET is_active=FALSE WHERE id=u;
    PERFORM pg_temp.td4_expect('Deactivation invalidates existing sessions',
        (SELECT auth_version=3 FROM staff WHERE id=u));
END $$;
ROLLBACK;
