-- =====================================================================
-- TutorDesk Billing service — schema (owned by the Billing service only)
-- Moved from the monolith's 001_init_schema.sql (TD-3): the money tables,
-- the exact money type and the A2 guards. Other services' tables
-- (families, students, classes, staff) are NOT here.
--
-- Cross-service rule: Billing keeps a small copy of each enrollment it bills
-- (billing_enrollments), registered by the Academic service. Inside Billing
-- every link still includes center_id, so a row of center A can never
-- point to a row of center B (NF-1).
-- =====================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Exact money (NF-6, A2): NUMERIC, never float; extra decimals are REJECTED, not rounded.
CREATE DOMAIN money_amount AS NUMERIC
    CHECK (VALUE >= 0 AND VALUE = round(VALUE, 2) AND VALUE < 10000000000000000);

CREATE TYPE currency_code   AS ENUM ('USD', 'LBP');
CREATE TYPE payment_channel AS ENUM ('cash', 'whish', 'omt');   -- M2

CREATE FUNCTION money_scale_ok(amount NUMERIC, cur currency_code)
RETURNS BOOLEAN LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT CASE cur WHEN 'USD' THEN amount = round(amount, 2)
                    WHEN 'LBP' THEN amount = round(amount, 0) END;
$$;

-- The center's current date (A3: Asia/Beirut). One place to change it.
CREATE FUNCTION center_today(p_center UUID) RETURNS DATE
LANGUAGE sql STABLE AS $$
    SELECT (now() AT TIME ZONE 'Asia/Beirut')::date;
$$;

CREATE FUNCTION set_updated_at() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END;
$$;

-- Copy of an enrollment from the Academic service (id = the enrollment's id there).
CREATE TABLE billing_enrollments (
    id                UUID PRIMARY KEY,
    center_id         UUID NOT NULL,
    family_id         UUID NOT NULL,
    student_id        UUID NOT NULL,
    tuition_currency  currency_code NOT NULL,
    tuition_amount    money_amount NOT NULL CHECK (tuition_amount > 0),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (center_id, id, tuition_currency),
    CHECK (money_scale_ok(tuition_amount, tuition_currency))
);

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
    FOREIGN KEY (center_id, enrollment_id, currency)
        REFERENCES billing_enrollments(center_id, id, tuition_currency) ON DELETE RESTRICT,
    CHECK (money_scale_ok(agreed_amount, currency)),
    CHECK (period_end >= period_start)
);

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

-- Money RECEIVED by the center (M2: TutorDesk records, never transfers).
CREATE TABLE payments (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    center_id      UUID NOT NULL,
    submission_id  UUID NOT NULL,          -- from the payment form (FR-11, TD-19)
    family_id      UUID NOT NULL,          -- a family of the Academic service
    currency       currency_code NOT NULL,
    amount         money_amount NOT NULL CHECK (amount > 0),
    channel        payment_channel NOT NULL,
    received_on    DATE NOT NULL,
    reference      TEXT,
    recorded_by    TEXT,                   -- staff id from the sign-in token
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (center_id, id),
    UNIQUE (center_id, id, currency),
    UNIQUE (center_id, submission_id),
    CHECK (money_scale_ok(amount, currency))
);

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
    FOREIGN KEY (center_id, payment_id, currency)
        REFERENCES payments(center_id, id, currency) ON DELETE RESTRICT,
    FOREIGN KEY (center_id, installment_id, currency)
        REFERENCES installments(center_id, id, currency) ON DELETE RESTRICT,
    CHECK (money_scale_ok(amount, currency))
);

-- A2: never allocate more than outstanding or more than the payment (row locks: safe under concurrency)
CREATE FUNCTION guard_allocation() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE inst_amount NUMERIC; pay_amount NUMERIC; inst_used NUMERIC; pay_used NUMERIC;
BEGIN
    SELECT amount INTO inst_amount FROM installments WHERE id = NEW.installment_id FOR UPDATE;
    SELECT amount INTO pay_amount  FROM payments     WHERE id = NEW.payment_id     FOR UPDATE;
    SELECT coalesce(sum(amount), 0) INTO inst_used FROM payment_allocations
     WHERE installment_id = NEW.installment_id AND id <> NEW.id;
    SELECT coalesce(sum(amount), 0) INTO pay_used FROM payment_allocations
     WHERE payment_id = NEW.payment_id AND id <> NEW.id;
    IF inst_used + NEW.amount > inst_amount THEN
        RAISE EXCEPTION 'Allocation exceeds installment outstanding amount' USING ERRCODE = 'check_violation';
    END IF;
    IF pay_used + NEW.amount > pay_amount THEN
        RAISE EXCEPTION 'Allocation exceeds unallocated payment amount' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER payment_allocations_guard BEFORE INSERT OR UPDATE ON payment_allocations
    FOR EACH ROW EXECUTE FUNCTION guard_allocation();

-- A2 / FR-9: a plan with allocated payments cannot be changed
CREATE FUNCTION plan_has_allocations(p_plan UUID) RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM payment_allocations pa
                   JOIN installments i ON i.id = pa.installment_id
                   WHERE i.tuition_plan_id = p_plan);
$$;
CREATE FUNCTION guard_paid_plan() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE plan UUID;
BEGIN
    IF TG_TABLE_NAME = 'tuition_plans' THEN plan := OLD.id;
    ELSIF TG_OP = 'INSERT' THEN plan := NEW.tuition_plan_id;
    ELSE plan := OLD.tuition_plan_id; END IF;
    IF plan_has_allocations(plan) THEN
        RAISE EXCEPTION 'Tuition plan % already has allocated payments and cannot be changed', plan
            USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER installments_paid_plan_guard BEFORE INSERT OR UPDATE OR DELETE ON installments
    FOR EACH ROW EXECUTE FUNCTION guard_paid_plan();
CREATE TRIGGER tuition_plans_paid_plan_guard BEFORE UPDATE OR DELETE ON tuition_plans
    FOR EACH ROW EXECUTE FUNCTION guard_paid_plan();

-- FR-12: remaining balance per installment, always calculated (overdue rule: TD-20)
CREATE VIEW installment_balances AS
SELECT i.center_id, i.id AS installment_id, i.tuition_plan_id, i.seq_no,
       e.id AS enrollment_id, e.family_id, e.student_id,
       i.currency, i.amount, i.due_date,
       coalesce(sum(pa.amount), 0)                 AS allocated,
       i.amount - coalesce(sum(pa.amount), 0)      AS remaining,
       (i.amount - coalesce(sum(pa.amount), 0) > 0
        AND i.due_date < center_today(i.center_id)) AS is_overdue
FROM installments i
JOIN tuition_plans p        ON p.id = i.tuition_plan_id
JOIN billing_enrollments e  ON e.id = p.enrollment_id
LEFT JOIN payment_allocations pa ON pa.installment_id = i.id
GROUP BY i.id, e.id;

CREATE INDEX enrollments_family_idx   ON billing_enrollments (center_id, family_id);
CREATE INDEX installments_due_idx     ON installments (center_id, due_date);
CREATE INDEX payments_family_idx      ON payments (center_id, family_id, received_on);
CREATE INDEX allocations_inst_idx     ON payment_allocations (installment_id);
CREATE INDEX allocations_payment_idx  ON payment_allocations (payment_id);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['billing_enrollments','tuition_plans','installments','payments','payment_allocations'] LOOP
        EXECUTE format('CREATE TRIGGER %I_set_updated_at BEFORE UPDATE ON %I
                        FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t, t);
    END LOOP;
END $$;

