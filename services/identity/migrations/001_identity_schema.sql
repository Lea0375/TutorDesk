-- =====================================================================
-- TutorDesk — TD-3: Data model with center_id on every table
--                   and an exact money type
-- Target: PostgreSQL 14+
-- Spec:   TutorDesk Personas, Features & Requirements (5 Oct 2026)
--
-- TD-3 acceptance criteria:
--   AC1  Every table except centers has a NOT NULL center_id.
--   AC2  Money uses an exact type; USD keeps 2 decimals, LBP 0.
--   AC3  Schema reviewed by Sandro and Ralph before merge.
-- Traces to: NF-1 (no cross-center access), NF-6 (exact money), A2.
--
-- Multi-center rule (NF-1, R2):
--   Every table has UNIQUE (center_id, id) and every foreign key
--   includes center_id, so a row in center A can NEVER reference a row
--   in center B. The database refuses it, not just the app.
-- =====================================================================

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- gen_random_uuid()

-- ---------------------------------------------------------------------
-- Shared types
-- ---------------------------------------------------------------------

-- Exact money (NF-6, A2). NUMERIC is an exact decimal, never float.
-- We do NOT use NUMERIC(18,2): it would silently ROUND 10.505 to 10.51.
-- Extra decimals are REJECTED instead. Per-currency precision
-- (USD 2, LBP 0) is enforced by money_scale_ok() on each table.
CREATE DOMAIN money_amount AS NUMERIC
    CHECK (VALUE >= 0
           AND VALUE = round(VALUE, 2)
           AND VALUE < 10000000000000000);

CREATE TYPE currency_code AS ENUM ('USD', 'LBP');                        -- M1

CREATE FUNCTION money_scale_ok(amount NUMERIC, cur currency_code)
RETURNS BOOLEAN LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT CASE cur
        WHEN 'USD' THEN amount = round(amount, 2)
        WHEN 'LBP' THEN amount = round(amount, 0)
    END;
$$;

CREATE TYPE staff_role        AS ENUM ('owner', 'manager', 'staff');    -- fine-grained permissions: TD-4
CREATE TYPE language_code     AS ENUM ('ar', 'fr', 'en');               -- FR-15
CREATE TYPE bac_track         AS ENUM ('general_sciences', 'life_sciences',
                                       'sociology_economics', 'literature_humanities'); -- FR-2, S3
CREATE TYPE enrollment_status AS ENUM ('confirmed', 'withdrawn', 'completed');
CREATE TYPE occurrence_status AS ENUM ('scheduled', 'held', 'cancelled');
CREATE TYPE attendance_status AS ENUM ('unmarked', 'present', 'absent'); -- FR-5, S1
CREATE TYPE makeup_status     AS ENUM ('pending', 'booked', 'completed', 'cancelled'); -- FR-6, S2
CREATE TYPE payment_channel   AS ENUM ('cash', 'whish', 'omt');          -- M2

CREATE FUNCTION set_updated_at() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

-- ---------------------------------------------------------------------
-- centers  (the only table WITHOUT center_id — it IS the center)
-- ---------------------------------------------------------------------
CREATE TABLE centers (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT NOT NULL,
    timezone    TEXT NOT NULL DEFAULT 'Asia/Beirut',   -- A3: "center date"
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE staff (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id   UUID NOT NULL REFERENCES centers(id) ON DELETE RESTRICT,
    full_name   TEXT NOT NULL,
    email       TEXT NOT NULL,
    phone       TEXT,
    role        staff_role NOT NULL,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (center_id, email)
);


COMMIT;
