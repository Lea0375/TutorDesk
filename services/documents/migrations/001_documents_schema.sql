-- Documents service (Sandro's TD-29 parent notices, moved out of the website).
-- The notice log belongs to this service only. Families and staff belong to other
-- services, so they are stored by id with no foreign keys (checked through their APIs).
BEGIN;

CREATE TYPE language_code AS ENUM ('ar', 'fr', 'en');          -- FR-15
CREATE TYPE notice_status AS ENUM ('draft', 'sent');           -- no 'delivered' on purpose (L3)
CREATE TYPE notice_kind   AS ENUM ('fee', 'lesson');

CREATE TABLE parent_notices (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id        UUID NOT NULL,
    family_id        UUID NOT NULL,
    kind             notice_kind NOT NULL,
    language         language_code NOT NULL,          -- the family's language when prepared
    recipient_name   TEXT NOT NULL CHECK (length(recipient_name) BETWEEN 1 AND 200),
    recipient_phone  TEXT CHECK (length(recipient_phone) <= 32),
    recipient_email  TEXT CHECK (length(recipient_email) <= 254),
    body             TEXT NOT NULL CHECK (length(btrim(body)) BETWEEN 1 AND 4000),
    status           notice_status NOT NULL DEFAULT 'draft',
    created_by       UUID NOT NULL,
    sent_by          UUID,
    sent_at          TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    -- EX-7.1: a notice always has someone to go to.
    CHECK (recipient_phone IS NOT NULL OR recipient_email IS NOT NULL),
    -- Sent exactly when the sender and time are recorded; a draft has neither.
    CHECK ((status = 'sent') = (sent_at IS NOT NULL AND sent_by IS NOT NULL))
);

CREATE INDEX parent_notices_family_idx ON parent_notices (center_id, family_id, created_at DESC);

COMMIT;
