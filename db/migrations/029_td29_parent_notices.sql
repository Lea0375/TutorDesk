-- TD-29 / FR-15, FR-16, EX-7.1, EX-7.2, L3: parent notices prepared in TutorDesk.
-- Staff copy or share a notice themselves, then mark it Sent. TutorDesk never sends
-- messages and never records delivery, so the status has only two values.
-- Numbered 029 after the ticket so it cannot collide with teammates' 010-019 files.
BEGIN;

CREATE TYPE notice_status AS ENUM ('draft', 'sent');   -- no 'delivered' on purpose (L3)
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
    FOREIGN KEY (center_id, family_id)  REFERENCES families(center_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (center_id, created_by) REFERENCES staff(center_id, id)    ON DELETE RESTRICT,
    FOREIGN KEY (center_id, sent_by)    REFERENCES staff(center_id, id)    ON DELETE RESTRICT,
    -- EX-7.1: a notice always has someone to go to.
    CHECK (recipient_phone IS NOT NULL OR recipient_email IS NOT NULL),
    -- Sent exactly when the sender and time are recorded; a draft has neither.
    CHECK ((status = 'sent') = (sent_at IS NOT NULL AND sent_by IS NOT NULL)),
    CHECK (status = 'sent' OR (sent_at IS NULL AND sent_by IS NULL))
);

CREATE INDEX parent_notices_family_idx ON parent_notices (center_id, family_id, created_at DESC);

COMMIT;
