-- =====================================================================
-- TutorDesk — TD-3: Data model with center_id on every table
--                   and an exact money type
-- Target: PostgreSQL 14+
-- Spec:   TutorDesk Personas, Features & Requirements (5 Oct 2026)
--
-- TD-3 acceptance criteria:
--   AC1  Every table except center_settings has a NOT NULL center_id.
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

CREATE TYPE language_code     AS ENUM ('ar', 'fr', 'en');               -- FR-15
CREATE TYPE bac_track         AS ENUM ('general_sciences', 'life_sciences',
                                       'sociology_economics', 'literature_humanities'); -- FR-2, S3
CREATE TYPE enrollment_status AS ENUM ('confirmed', 'withdrawn', 'completed');
CREATE TYPE occurrence_status AS ENUM ('scheduled', 'held', 'cancelled');
CREATE TYPE attendance_status AS ENUM ('unmarked', 'present', 'absent'); -- FR-5, S1
CREATE TYPE makeup_status     AS ENUM ('pending', 'booked', 'completed', 'cancelled'); -- FR-6, S2

CREATE FUNCTION set_updated_at() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

-- ---------------------------------------------------------------------
-- center_settings  (the only table WITHOUT center_id — it IS the center)
-- ---------------------------------------------------------------------
CREATE TABLE center_settings (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT NOT NULL,
    timezone    TEXT NOT NULL DEFAULT 'Asia/Beirut',   -- A3: "center date"
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE families (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id           UUID NOT NULL ,
    parent_name         TEXT NOT NULL,
    phone               TEXT,
    email               TEXT,
    preferred_language  language_code,        -- FR-15; may be missing (EX-7.1)
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id)
);

-- ---------------------------------------------------------------------
-- students
-- ---------------------------------------------------------------------
CREATE TABLE students (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id      UUID NOT NULL,
    family_id      UUID NOT NULL,
    first_name     TEXT NOT NULL,
    last_name      TEXT NOT NULL,
    date_of_birth  DATE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    FOREIGN KEY (center_id, family_id) REFERENCES families(center_id, id) ON DELETE RESTRICT
);

-- ---------------------------------------------------------------------
-- classes  (FR-2: schedule, positive-integer capacity, Bac track/exam period)
-- ---------------------------------------------------------------------
CREATE TABLE classes (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id        UUID NOT NULL,
    submission_id    UUID NOT NULL DEFAULT gen_random_uuid(),  -- EX-2.3 reconcile lost save
    name             TEXT NOT NULL,
    subject          TEXT,
    level            TEXT,                       -- A1: center defines compatible subjects/levels
    bac_track        bac_track,                  -- NULL for non-Bac classes
    exam_period      TEXT,
    max_enrollment   INTEGER NOT NULL CHECK (max_enrollment > 0),   -- FR-2, EX-2.1
    weekday          SMALLINT NOT NULL CHECK (weekday BETWEEN 0 AND 6),  -- 0 = Sunday
    start_time       TIME NOT NULL,
    end_time         TIME NOT NULL,
    start_date       DATE NOT NULL,
    end_date         DATE,
    tutor_id         UUID,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (center_id, submission_id),
    CHECK (end_time > start_time),
    CHECK (end_date IS NULL OR end_date >= start_date)
);

-- ---------------------------------------------------------------------
-- class_occurrences  (one actual lesson; availability is per occurrence, FR-3)
-- ---------------------------------------------------------------------
CREATE TABLE class_occurrences (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id   UUID NOT NULL,
    class_id    UUID NOT NULL,
    starts_at   TIMESTAMPTZ NOT NULL,
    ends_at     TIMESTAMPTZ NOT NULL,
    status      occurrence_status NOT NULL DEFAULT 'scheduled',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (class_id, starts_at),
    FOREIGN KEY (center_id, class_id) REFERENCES classes(center_id, id) ON DELETE RESTRICT,
    CHECK (ends_at > starts_at)
);

-- ---------------------------------------------------------------------
-- enrollments  (FR-1: student + class + agreed tuition amount/currency)
-- ---------------------------------------------------------------------
CREATE TABLE enrollments (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id         UUID NOT NULL,
    submission_id     UUID NOT NULL DEFAULT gen_random_uuid(),  -- EX-1.3 no duplicate on retry
    class_id          UUID NOT NULL,
    student_id        UUID NOT NULL,
    tuition_currency  currency_code NOT NULL,
    tuition_amount    money_amount NOT NULL CHECK (tuition_amount > 0),
    status            enrollment_status NOT NULL DEFAULT 'confirmed',
    enrolled_on       DATE NOT NULL DEFAULT CURRENT_DATE,
    ended_on          DATE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (center_id, id, tuition_currency),     -- plans must use the same currency
    UNIQUE (center_id, submission_id),
    FOREIGN KEY (center_id, class_id)   REFERENCES classes(center_id, id)  ON DELETE RESTRICT,
    FOREIGN KEY (center_id, student_id) REFERENCES students(center_id, id) ON DELETE RESTRICT,
    CHECK (money_scale_ok(tuition_amount, tuition_currency)),
    CHECK (ended_on IS NULL OR ended_on >= enrolled_on)
);
CREATE UNIQUE INDEX enrollments_one_confirmed_per_class
    ON enrollments (class_id, student_id) WHERE status = 'confirmed';

-- ---------------------------------------------------------------------
-- attendance  (FR-5: Present / Absent / Unmarked — Unmarked is never Absent)
-- ---------------------------------------------------------------------
CREATE TABLE attendance (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id      UUID NOT NULL,
    occurrence_id  UUID NOT NULL,
    student_id     UUID NOT NULL,
    status         attendance_status NOT NULL DEFAULT 'unmarked',
    recorded_by    UUID,
    recorded_at    TIMESTAMPTZ,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (center_id, id, status),               -- lets makeups require status = absent
    UNIQUE (occurrence_id, student_id),
    FOREIGN KEY (center_id, occurrence_id) REFERENCES class_occurrences(center_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (center_id, student_id)    REFERENCES students(center_id, id)          ON DELETE RESTRICT
);

-- ---------------------------------------------------------------------
-- makeups  (FR-6: at most one ACTIVE makeup per absence, linked to the
--           missed lesson and a compatible occurrence)
-- ---------------------------------------------------------------------
CREATE TABLE makeups (
    id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id              UUID NOT NULL,
    student_id             UUID NOT NULL,
    missed_attendance_id   UUID NOT NULL,
    -- Always 'absent': the FK below means a makeup can only exist for an
    -- absence, and that absence can't be flipped to present while linked.
    missed_status          attendance_status NOT NULL DEFAULT 'absent'
                           CHECK (missed_status = 'absent'),
    makeup_occurrence_id   UUID,                  -- NULL while Pending (EX-3.2)
    status                 makeup_status NOT NULL DEFAULT 'pending',
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    FOREIGN KEY (center_id, student_id) REFERENCES students(center_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (center_id, missed_attendance_id, missed_status)
        REFERENCES attendance(center_id, id, status) ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (center_id, makeup_occurrence_id)
        REFERENCES class_occurrences(center_id, id) ON DELETE RESTRICT,
    CHECK (status IN ('pending', 'cancelled') OR makeup_occurrence_id IS NOT NULL)
);
CREATE UNIQUE INDEX makeups_one_active_per_absence
    ON makeups (missed_attendance_id) WHERE status IN ('pending', 'booked');   -- EX-3.3


COMMIT;
