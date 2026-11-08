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

-- ---------------------------------------------------------------------
-- staff  (FR-18: assigned center + role)
-- ---------------------------------------------------------------------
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

-- ---------------------------------------------------------------------
-- families  (parent contact + preferred language)
-- ---------------------------------------------------------------------
CREATE TABLE families (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id           UUID NOT NULL REFERENCES centers(id) ON DELETE RESTRICT,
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
    FOREIGN KEY (center_id, tutor_id) REFERENCES staff(center_id, id) ON DELETE RESTRICT,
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
    FOREIGN KEY (center_id, student_id)    REFERENCES students(center_id, id)          ON DELETE RESTRICT,
    FOREIGN KEY (center_id, recorded_by)   REFERENCES staff(center_id, id)             ON DELETE RESTRICT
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

-- ---------------------------------------------------------------------
-- tuition_plans  (FR-8: agreed amount + currency for a billing period)
-- ---------------------------------------------------------------------
CREATE TABLE tuition_plans (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id      UUID NOT NULL,
    enrollment_id  UUID NOT NULL,
    currency       currency_code NOT NULL,
    agreed_amount  money_amount NOT NULL CHECK (agreed_amount > 0),
    period_start   DATE NOT NULL,
    period_end     DATE NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (center_id, id, currency),
    UNIQUE (enrollment_id, period_start),
    -- Same center AND same currency as the enrollment's agreed tuition:
    FOREIGN KEY (center_id, enrollment_id, currency)
        REFERENCES enrollments(center_id, id, tuition_currency) ON DELETE RESTRICT,
    CHECK (money_scale_ok(agreed_amount, currency)),
    CHECK (period_end >= period_start)
);

-- ---------------------------------------------------------------------
-- installments  (FR-8: amount, currency, due date; FR-9: positive, same currency)
-- No stored "status": balance and overdue are DERIVED (FR-12), see view below.
-- ---------------------------------------------------------------------
CREATE TABLE installments (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id        UUID NOT NULL,
    tuition_plan_id  UUID NOT NULL,
    seq_no           SMALLINT NOT NULL CHECK (seq_no > 0),
    currency         currency_code NOT NULL,
    amount           money_amount NOT NULL CHECK (amount > 0),
    due_date         DATE NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (center_id, id, currency),
    UNIQUE (tuition_plan_id, seq_no),
    FOREIGN KEY (center_id, tuition_plan_id, currency)
        REFERENCES tuition_plans(center_id, id, currency) ON DELETE RESTRICT,
    CHECK (money_scale_ok(amount, currency))
);

-- ---------------------------------------------------------------------
-- payments  (FR-10: family, positive amount, USD/LBP, channel, received date;
--            FR-11: submission_id makes a retried Save return the same payment)
-- TutorDesk only RECORDS money received; it never transfers it (M2).
-- ---------------------------------------------------------------------
CREATE TABLE payments (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id      UUID NOT NULL,
    submission_id  UUID NOT NULL,        -- generated by the client form, no default on purpose
    family_id      UUID NOT NULL,
    currency       currency_code NOT NULL,
    amount         money_amount NOT NULL CHECK (amount > 0),
    channel        payment_channel NOT NULL,
    received_on    DATE NOT NULL,
    reference      TEXT,                 -- e.g. Whish/OMT transaction number
    recorded_by    UUID,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (center_id, id, currency),
    UNIQUE (center_id, submission_id),   -- M4: double-click / timeout never duplicates
    FOREIGN KEY (center_id, family_id)   REFERENCES families(center_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (center_id, recorded_by) REFERENCES staff(center_id, id)    ON DELETE RESTRICT,
    CHECK (money_scale_ok(amount, currency))
);

-- ---------------------------------------------------------------------
-- payment_allocations  (FR-10: same currency, never above outstanding)
-- ---------------------------------------------------------------------
CREATE TABLE payment_allocations (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id       UUID NOT NULL,
    payment_id      UUID NOT NULL,
    installment_id  UUID NOT NULL,
    currency        currency_code NOT NULL,
    amount          money_amount NOT NULL CHECK (amount > 0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (payment_id, installment_id),
    -- A2 / EX-5.2: no conversion — payment and installment share the currency.
    FOREIGN KEY (center_id, payment_id, currency)
        REFERENCES payments(center_id, id, currency) ON DELETE RESTRICT,
    FOREIGN KEY (center_id, installment_id, currency)
        REFERENCES installments(center_id, id, currency) ON DELETE RESTRICT,
    CHECK (money_scale_ok(amount, currency))
);

-- ---------------------------------------------------------------------
-- A2 guard 1: never allocate more than the installment's outstanding
-- amount, or more than the payment itself. Rows are locked FOR UPDATE so
-- two staff allocating at the same moment cannot both slip through.
-- ---------------------------------------------------------------------
CREATE FUNCTION guard_allocation() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    inst_amount NUMERIC;  inst_cur currency_code;
    pay_amount  NUMERIC;  pay_cur  currency_code;
    inst_used   NUMERIC;
    pay_used    NUMERIC;
BEGIN
    SELECT amount, currency INTO inst_amount, inst_cur FROM installments WHERE id = NEW.installment_id FOR UPDATE;
    SELECT amount, currency INTO pay_amount,  pay_cur  FROM payments     WHERE id = NEW.payment_id     FOR UPDATE;

    -- EX-5.2: clear message for currency mismatch (the FKs also enforce it).
    IF inst_cur IS DISTINCT FROM NEW.currency OR pay_cur IS DISTINCT FROM NEW.currency THEN
        RAISE EXCEPTION 'Currency mismatch: payment %, installment %, allocation % (no automatic conversion, A2)',
            pay_cur, inst_cur, NEW.currency USING ERRCODE = 'foreign_key_violation';
    END IF;

    SELECT coalesce(sum(amount), 0) INTO inst_used FROM payment_allocations
     WHERE installment_id = NEW.installment_id AND id <> NEW.id;
    SELECT coalesce(sum(amount), 0) INTO pay_used FROM payment_allocations
     WHERE payment_id = NEW.payment_id AND id <> NEW.id;

    IF inst_used + NEW.amount > inst_amount THEN
        RAISE EXCEPTION 'Allocation exceeds installment outstanding amount (outstanding: %)',
            inst_amount - inst_used USING ERRCODE = 'check_violation';
    END IF;
    IF pay_used + NEW.amount > pay_amount THEN
        RAISE EXCEPTION 'Allocation exceeds unallocated payment amount (unallocated: %)',
            pay_amount - pay_used USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER payment_allocations_guard
    BEFORE INSERT OR UPDATE ON payment_allocations
    FOR EACH ROW EXECUTE FUNCTION guard_allocation();

-- ---------------------------------------------------------------------
-- A2 guard 2 (FR-9, EX-4.3): a plan with allocated payments cannot be
-- overwritten — no editing/deleting its installments, no adding new ones,
-- no changing the plan itself.
-- ---------------------------------------------------------------------
CREATE FUNCTION plan_has_allocations(p_plan UUID) RETURNS BOOLEAN
LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1 FROM payment_allocations pa
        JOIN installments i ON i.id = pa.installment_id
        WHERE i.tuition_plan_id = p_plan);
$$;

CREATE FUNCTION guard_paid_plan() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE plan UUID;
BEGIN
    IF TG_TABLE_NAME = 'tuition_plans' THEN
        plan := OLD.id;
    ELSIF TG_OP = 'INSERT' THEN
        plan := NEW.tuition_plan_id;
    ELSE
        plan := OLD.tuition_plan_id;
    END IF;

    IF plan_has_allocations(plan) THEN
        RAISE EXCEPTION 'Tuition plan % already has allocated payments and cannot be changed (needs adjustment policy, A2)', plan
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER installments_paid_plan_guard
    BEFORE INSERT OR UPDATE OR DELETE ON installments
    FOR EACH ROW EXECUTE FUNCTION guard_paid_plan();
CREATE TRIGGER tuition_plans_paid_plan_guard
    BEFORE UPDATE OR DELETE ON tuition_plans
    FOR EACH ROW EXECUTE FUNCTION guard_paid_plan();

-- ---------------------------------------------------------------------
-- FR-12 / A3: remaining balance and overdue, derived (never stored).
-- Overdue only when balance > 0 AND due date is before the CENTER's date.
-- ---------------------------------------------------------------------
CREATE VIEW installment_balances AS
SELECT
    i.center_id,
    i.id                                            AS installment_id,
    i.tuition_plan_id,
    e.student_id,
    s.family_id,
    i.currency,
    i.amount,
    i.due_date,
    coalesce(sum(pa.amount), 0)                     AS allocated,
    i.amount - coalesce(sum(pa.amount), 0)          AS remaining,
    (i.amount - coalesce(sum(pa.amount), 0) > 0
     AND i.due_date < (now() AT TIME ZONE c.timezone)::date) AS is_overdue
FROM installments i
JOIN centers c        ON c.id = i.center_id
JOIN tuition_plans tp ON tp.id = i.tuition_plan_id
JOIN enrollments e    ON e.id = tp.enrollment_id
JOIN students s       ON s.id = e.student_id
LEFT JOIN payment_allocations pa ON pa.installment_id = i.id
GROUP BY i.id, c.timezone, e.student_id, s.family_id;

-- ---------------------------------------------------------------------
-- Indexes for common center-scoped queries (NF-3)
-- ---------------------------------------------------------------------
CREATE INDEX students_family_idx        ON students (center_id, family_id);
CREATE INDEX occurrences_class_time_idx ON class_occurrences (center_id, class_id, starts_at);
CREATE INDEX enrollments_class_idx      ON enrollments (center_id, class_id) WHERE status = 'confirmed';
CREATE INDEX enrollments_student_idx    ON enrollments (center_id, student_id);
CREATE INDEX attendance_student_idx     ON attendance (center_id, student_id);
CREATE INDEX makeups_occurrence_idx     ON makeups (center_id, makeup_occurrence_id) WHERE status = 'booked';
CREATE INDEX installments_due_idx       ON installments (center_id, due_date);
CREATE INDEX payments_family_idx        ON payments (center_id, family_id, received_on);
CREATE INDEX allocations_installment_idx ON payment_allocations (installment_id);

-- ---------------------------------------------------------------------
-- updated_at triggers on every table
-- ---------------------------------------------------------------------
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'centers','staff','families','students','classes','class_occurrences',
        'enrollments','attendance','makeups','tuition_plans','installments',
        'payments','payment_allocations'
    ] LOOP
        EXECUTE format(
            'CREATE TRIGGER %I_set_updated_at BEFORE UPDATE ON %I
             FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t, t);
    END LOOP;
END $$;

COMMIT;
