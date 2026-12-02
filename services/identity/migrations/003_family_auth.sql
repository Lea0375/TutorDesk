-- TD-38: provisioned family credentials; no public registration or browser-selected center.
BEGIN;
CREATE TABLE family_directory (
 id UUID PRIMARY KEY, center_id UUID NOT NULL REFERENCES centers(id), parent_name TEXT NOT NULL,
 UNIQUE(center_id,id)
);
CREATE TABLE family_accounts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id UUID NOT NULL,
    family_id UUID NOT NULL,
    login_name TEXT NOT NULL UNIQUE CHECK (login_name=lower(login_name)),
    password_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    auth_version INTEGER NOT NULL DEFAULT 1 CHECK (auth_version>0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(center_id,id),
    UNIQUE(center_id,family_id),
    FOREIGN KEY(center_id,family_id) REFERENCES family_directory(center_id,id) ON DELETE RESTRICT
);
CREATE TABLE family_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id UUID NOT NULL,
    account_id UUID NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    auth_version INTEGER NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY(center_id,account_id) REFERENCES family_accounts(center_id,id) ON DELETE CASCADE
);
CREATE INDEX family_sessions_expiry ON family_sessions(expires_at);
CREATE FUNCTION td38_revoke_changed_account() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.password_hash,NEW.login_name,NEW.is_active,NEW.family_id,NEW.center_id)
       IS DISTINCT FROM (OLD.password_hash,OLD.login_name,OLD.is_active,OLD.family_id,OLD.center_id) THEN
        NEW.auth_version := OLD.auth_version+1;
    ELSE NEW.auth_version := OLD.auth_version; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER family_account_auth_changed BEFORE UPDATE ON family_accounts
FOR EACH ROW EXECUTE FUNCTION td38_revoke_changed_account();
COMMIT;
