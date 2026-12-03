BEGIN;
ALTER TABLE families ADD COLUMN archived_at timestamptz;
ALTER TABLE students ADD COLUMN archived_at timestamptz;
ALTER TABLE classes ADD COLUMN archived_at timestamptz;
CREATE TABLE owner_center_access (
 center_id uuid NOT NULL,
 owner_staff_id uuid NOT NULL REFERENCES staff(id) ON DELETE RESTRICT,
 target_staff_id uuid NOT NULL REFERENCES staff(id) ON DELETE RESTRICT,
 PRIMARY KEY(owner_staff_id,target_staff_id), CHECK(owner_staff_id<>target_staff_id),
 FOREIGN KEY(center_id,owner_staff_id) REFERENCES staff(center_id,id) ON DELETE RESTRICT
);
CREATE TABLE account_setup_links (
 token_hash text PRIMARY KEY CHECK(token_hash ~ '^[0-9a-f]{64}$'),
 kind text NOT NULL CHECK(kind IN ('staff','family')),
 center_id uuid NOT NULL REFERENCES centers(id) ON DELETE RESTRICT,
 subject_id uuid NOT NULL,login_name text NOT NULL,
 issued_by uuid NOT NULL,
 FOREIGN KEY(center_id,issued_by) REFERENCES staff(center_id,id) ON DELETE RESTRICT,
 expires_at timestamptz NOT NULL
);
CREATE FUNCTION management_active_enrollment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.status='confirmed' THEN
  PERFORM 1 FROM classes WHERE id=NEW.class_id AND center_id=NEW.center_id AND archived_at IS NULL FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Restore the class before enrolling' USING ERRCODE='23514'; END IF;
  PERFORM 1 FROM students s JOIN families f ON f.center_id=s.center_id AND f.id=s.family_id
   WHERE s.id=NEW.student_id AND s.center_id=NEW.center_id AND s.archived_at IS NULL AND f.archived_at IS NULL FOR SHARE OF s,f;
  IF NOT FOUND THEN RAISE EXCEPTION 'Restore the family/student before enrolling' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
-- Run after td10_enrollment_lock so concurrent inserts never upgrade shared class locks.
CREATE TRIGGER zz_management_active_enrollment BEFORE INSERT OR UPDATE ON enrollments
FOR EACH ROW EXECUTE FUNCTION management_active_enrollment();
CREATE OR REPLACE FUNCTION td4_sync_staff_auth() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.access_role='owner_manager' THEN
        IF NEW.role <> 'owner' THEN NEW.role:='manager'; END IF;
    ELSIF NEW.access_role IS NOT NULL THEN
        NEW.role:='staff';
    END IF;
    IF TG_OP='UPDATE' THEN
        IF NEW.access_role IS DISTINCT FROM OLD.access_role
           OR NEW.center_id IS DISTINCT FROM OLD.center_id
           OR NEW.is_active IS DISTINCT FROM OLD.is_active
           OR NEW.auth_version IS DISTINCT FROM OLD.auth_version THEN
            NEW.auth_version:=OLD.auth_version+1;
        ELSE
            NEW.auth_version:=OLD.auth_version;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION management_password_changed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.password_hash IS DISTINCT FROM OLD.password_hash THEN
  UPDATE staff SET auth_version=auth_version+1 WHERE id=NEW.staff_id AND center_id=NEW.center_id;
  DELETE FROM staff_sessions WHERE staff_id=NEW.staff_id AND center_id=NEW.center_id;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER management_password_changed AFTER UPDATE ON staff_credentials
FOR EACH ROW EXECUTE FUNCTION management_password_changed();

CREATE TABLE demo_setup_receipts (
 center_id uuid PRIMARY KEY REFERENCES centers(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now()
);


-- Adopt only the two known reference-demo owner identities on an existing demo.
-- This never grants another staff member access and never reseeds business rows.
INSERT INTO owner_center_access(center_id,owner_staff_id,target_staff_id)
SELECT s.center_id,s.id,t.id FROM staff s CROSS JOIN staff t
WHERE s.id='56cb012e-cbca-53fb-8361-d217e99e526a'::uuid
 AND s.center_id='90e5ecdd-20f6-5844-b045-f9e93943bb5e'::uuid
 AND t.id='7e549586-d958-5189-bffa-0ebe65ae7720'::uuid
 AND s.is_active AND t.is_active AND s.access_role='owner_manager' AND t.access_role='owner_manager'
ON CONFLICT DO NOTHING;

COMMIT;
