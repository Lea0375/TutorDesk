-- TD-4 / FR-18 / UC-8 / EX-8.1. Apply as a NEW migration after TD-3/8/9/10.
BEGIN;
ALTER TABLE staff ADD COLUMN access_role TEXT
    CHECK (access_role IN ('owner_manager','attendance_staff','billing_staff'));
ALTER TABLE staff ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 1 CHECK (auth_version>0);
-- Preserve known administrators. Do not guess a generic staff member's role.
UPDATE staff SET access_role='owner_manager' WHERE role IN ('owner','manager');

CREATE FUNCTION td4_sync_staff_auth() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.access_role='owner_manager' THEN
        IF NEW.role <> 'owner' THEN NEW.role:='manager'; END IF;
    ELSIF NEW.access_role IS NOT NULL THEN
        NEW.role:='staff';
    END IF;
    IF TG_OP='UPDATE' THEN
        IF NEW.access_role IS DISTINCT FROM OLD.access_role
           OR NEW.center_id IS DISTINCT FROM OLD.center_id
           OR NEW.is_active IS DISTINCT FROM OLD.is_active THEN
            NEW.auth_version:=OLD.auth_version+1;
        ELSE
            NEW.auth_version:=OLD.auth_version;
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER td4_staff_auth_version BEFORE INSERT OR UPDATE ON staff
FOR EACH ROW EXECUTE FUNCTION td4_sync_staff_auth();

CREATE TABLE staff_credentials (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id UUID NOT NULL,
    staff_id UUID NOT NULL UNIQUE,
    login_name TEXT NOT NULL UNIQUE
        CHECK (login_name=lower(btrim(login_name))
               AND login_name ~ '^[a-z0-9][a-z0-9._@+\-]{2,127}$'),
    password_hash TEXT NOT NULL CHECK (password_hash LIKE 'scrypt:%'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(center_id,id),
    FOREIGN KEY(center_id,staff_id) REFERENCES staff(center_id,id)
        ON UPDATE CASCADE ON DELETE RESTRICT
);
CREATE TRIGGER staff_credentials_set_updated_at BEFORE UPDATE ON staff_credentials
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE staff_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id UUID NOT NULL,
    staff_id UUID NOT NULL,
    token_hash TEXT NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    auth_version INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL CHECK (expires_at>created_at),
    UNIQUE(center_id,id),
    FOREIGN KEY(center_id,staff_id) REFERENCES staff(center_id,id)
        ON UPDATE CASCADE ON DELETE RESTRICT
);
CREATE INDEX staff_sessions_expiry_idx ON staff_sessions(expires_at);
CREATE INDEX staff_sessions_staff_idx ON staff_sessions(center_id,staff_id);
COMMIT;
