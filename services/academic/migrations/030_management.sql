ALTER TABLE families ADD COLUMN archived_at timestamptz;
ALTER TABLE students ADD COLUMN archived_at timestamptz;
ALTER TABLE classes ADD COLUMN archived_at timestamptz;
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
