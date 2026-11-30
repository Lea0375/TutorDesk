-- =====================================================================
-- TutorDesk — TD-11: Tuition plan with installments and validation
-- Traces to: FR-8, FR-9, UC-4 (TC-4.1 to TC-4.4)
-- Billing service. Builds on 001_billing_schema.sql (enrollment copies live in billing_enrollments).
--
-- 1. save_tuition_plan(...) — the ONE way the app saves a plan.
--    Validates everything first and, if anything is wrong, saves NOTHING
--    and returns every problem with the field it belongs to, e.g.
--      [{"field":"installments[1].due_date","code":"required",...},
--       {"field":"installments_total","code":"total_mismatch","difference":"10",...}]
--    The app shows these next to the right fields (UC-4 EX-4.1, EX-4.2).
--
-- 2. A deferred constraint trigger: even if someone bypasses the
--    function, a plan whose installments don't add up to the agreed
--    amount can never be committed.
-- =====================================================================


-- ---------------------------------------------------------------------
-- Parsing helpers: return NULL instead of crashing on bad input
-- ---------------------------------------------------------------------
CREATE FUNCTION try_numeric(t TEXT) RETURNS NUMERIC
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE n NUMERIC;
BEGIN
    IF t IS NULL OR btrim(t) = '' THEN RETURN NULL; END IF;
    n := btrim(t)::numeric;
    IF n::text IN ('NaN', 'Infinity', '-Infinity') THEN RETURN NULL; END IF;
    RETURN n;
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;

CREATE FUNCTION try_date(t TEXT) RETURNS DATE
LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF t IS NULL OR t !~ '^\d{4}-\d{2}-\d{2}$' THEN RETURN NULL; END IF;   -- ISO only: 2026-10-10
    RETURN t::date;
EXCEPTION WHEN others THEN
    RETURN NULL;   -- e.g. 2026-02-30
END $$;

-- Returns an error code for a money amount, or NULL if it is valid.
CREATE FUNCTION money_error(amount NUMERIC, cur currency_code) RETURNS TEXT
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN amount IS NULL                          THEN 'not_a_number'
        WHEN amount <= 0                             THEN 'must_be_positive'
        WHEN amount >= 10000000000000000             THEN 'too_large'
        WHEN cur IS NOT NULL AND NOT money_scale_ok(amount, cur)
                                                     THEN 'too_many_decimals'
    END;
$$;

CREATE FUNCTION field_error(field TEXT, code TEXT, message TEXT) RETURNS JSONB
LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_build_object('field', field, 'code', code, 'message', message);
$$;

-- ---------------------------------------------------------------------
-- save_tuition_plan
--   p_amounts are TEXT on purpose: the app sends "60.00", never a float.
--   p_installments: [{"amount":"60","currency":"USD","due_date":"2026-10-10"}, ...]
--   Creates the plan, or replaces an existing UNPAID plan for the same
--   enrollment and period. Returns the plan id.
-- ---------------------------------------------------------------------
CREATE FUNCTION save_tuition_plan(
    p_center_id      UUID,
    p_enrollment_id  UUID,
    p_currency       TEXT,
    p_agreed_amount  TEXT,
    p_period_start   DATE,
    p_period_end     DATE,
    p_installments   JSONB
) RETURNS UUID
LANGUAGE plpgsql AS $$
DECLARE
    errors        JSONB := '[]'::jsonb;
    cur           currency_code;
    agreed        NUMERIC;
    enr_currency  currency_code;
    v_plan_id     UUID;
    inst          JSONB;
    idx           INT := 0;
    amt           NUMERIC;
    err           TEXT;
    inst_cur      TEXT;
    total         NUMERIC := 0;
    amounts_ok    BOOLEAN := TRUE;
    diff          NUMERIC;
BEGIN
    -- Plan currency
    IF p_currency IN ('USD', 'LBP') THEN
        cur := p_currency::currency_code;
    ELSE
        errors := errors || field_error('currency', 'invalid_currency', 'Currency must be USD or LBP');
    END IF;

    -- Agreed amount (EX-4.2 / NF-6 precision)
    agreed := try_numeric(p_agreed_amount);
    err := money_error(agreed, cur);
    IF err IS NOT NULL THEN
        errors := errors || field_error('agreed_amount', err,
            CASE err WHEN 'too_many_decimals' THEN 'USD allows 2 decimals, LBP allows none'
                     ELSE 'Agreed amount must be a positive number' END);
        agreed := NULL;
    END IF;

    -- Billing period
    IF p_period_start IS NULL THEN
        errors := errors || field_error('period_start', 'required', 'Billing period start is required');
    END IF;
    IF p_period_end IS NULL THEN
        errors := errors || field_error('period_end', 'required', 'Billing period end is required');
    ELSIF p_period_start IS NOT NULL AND p_period_end < p_period_start THEN
        errors := errors || field_error('period_end', 'before_start', 'Billing period end is before its start');
    END IF;

    -- Enrollment must exist IN THIS CENTER (NF-1: don't reveal other centers)
    SELECT tuition_currency INTO enr_currency
      FROM billing_enrollments WHERE id = p_enrollment_id AND center_id = p_center_id;
    IF NOT FOUND THEN
        errors := errors || field_error('enrollment_id', 'not_found', 'Enrollment not found');
    ELSIF cur IS NOT NULL AND enr_currency <> cur THEN
        errors := errors || field_error('currency', 'differs_from_enrollment',
            format('This enrollment''s tuition is in %s', enr_currency));
    END IF;

    -- Installments (EX-4.2)
    IF p_installments IS NULL OR jsonb_typeof(p_installments) <> 'array'
       OR jsonb_array_length(p_installments) = 0 THEN
        errors := errors || field_error('installments', 'required', 'Add at least one installment');
    ELSE
        FOR inst IN SELECT value FROM jsonb_array_elements(p_installments) LOOP
            amt := try_numeric(inst ->> 'amount');
            err := money_error(amt, cur);
            IF err IS NOT NULL THEN
                errors := errors || field_error(format('installments[%s].amount', idx), err,
                    CASE err WHEN 'too_many_decimals' THEN 'USD allows 2 decimals, LBP allows none'
                             ELSE 'Amount must be greater than 0' END);
                amounts_ok := FALSE;
            ELSE
                total := total + amt;
            END IF;

            IF try_date(inst ->> 'due_date') IS NULL THEN
                errors := errors || field_error(format('installments[%s].due_date', idx), 'required',
                    'A valid due date (YYYY-MM-DD) is required');
            END IF;

            inst_cur := inst ->> 'currency';
            IF inst_cur IS NULL OR inst_cur NOT IN ('USD', 'LBP') THEN
                errors := errors || field_error(format('installments[%s].currency', idx), 'invalid_currency',
                    'Currency must be USD or LBP');
            ELSIF cur IS NOT NULL AND inst_cur <> cur::text THEN
                errors := errors || field_error(format('installments[%s].currency', idx), 'currency_mismatch',
                    format('Installment is in %s but the plan is in %s (no mixed currencies)', inst_cur, cur));
            END IF;

            idx := idx + 1;
        END LOOP;

        -- Total must equal the agreed fee (EX-4.1 / TC-4.2): show the difference
        IF amounts_ok AND agreed IS NOT NULL AND total <> agreed THEN
            diff := abs(agreed - total);
            errors := errors || (field_error('installments_total', 'total_mismatch',
                format('Installments total %s %s but the agreed fee is %s %s: %s %s %s',
                       cur, total, cur, agreed, cur, diff,
                       CASE WHEN total < agreed THEN 'short' ELSE 'over' END))
                || jsonb_build_object(
                       'expected',   agreed::text,
                       'actual',     total::text,
                       'difference', diff::text,
                       'direction',  CASE WHEN total < agreed THEN 'short' ELSE 'over' END));
        END IF;
    END IF;

    -- A plan that already has payments can't be overwritten (EX-4.3 / TC-4.4)
    IF jsonb_array_length(errors) = 0 THEN
        SELECT id INTO v_plan_id FROM tuition_plans
         WHERE enrollment_id = p_enrollment_id AND period_start = p_period_start
         FOR UPDATE;
        IF FOUND AND plan_has_allocations(v_plan_id) THEN
            errors := errors || field_error('plan', 'plan_has_payments',
                'This plan already has payments allocated and cannot be changed (adjustment policy pending, A2)');
        END IF;
    END IF;

    -- Anything wrong: save NOTHING, report everything
    IF jsonb_array_length(errors) > 0 THEN
        RAISE EXCEPTION 'tuition_plan_invalid'
            USING ERRCODE = '22023', DETAIL = errors::text;
    END IF;

    -- Save: create, or replace an unpaid plan for the same period
    IF v_plan_id IS NULL THEN
        INSERT INTO tuition_plans (center_id, enrollment_id, currency, agreed_amount, period_start, period_end)
        VALUES (p_center_id, p_enrollment_id, cur, agreed, p_period_start, p_period_end)
        RETURNING id INTO v_plan_id;
    ELSE
        DELETE FROM installments WHERE tuition_plan_id = v_plan_id;
        UPDATE tuition_plans
           SET agreed_amount = agreed, period_end = p_period_end
         WHERE id = v_plan_id;
    END IF;

    INSERT INTO installments (center_id, tuition_plan_id, seq_no, currency, amount, due_date)
    SELECT p_center_id, v_plan_id, ord, cur, try_numeric(e ->> 'amount'), try_date(e ->> 'due_date')
      FROM jsonb_array_elements(p_installments) WITH ORDINALITY AS t(e, ord);

    RETURN v_plan_id;
END $$;

-- ---------------------------------------------------------------------
-- Safety net (FR-9): at COMMIT, every plan must have at least one
-- installment and the installments must add up to the agreed amount.
-- Deferred so a plan and its installments can be inserted in steps.
-- ---------------------------------------------------------------------
CREATE FUNCTION check_plan_total() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    pid     UUID;
    agreed  NUMERIC;
    total   NUMERIC;
    n       INT;
BEGIN
    IF TG_TABLE_NAME = 'tuition_plans' THEN
        pid := NEW.id;
    ELSIF TG_OP = 'DELETE' THEN
        pid := OLD.tuition_plan_id;
    ELSE
        pid := NEW.tuition_plan_id;
    END IF;

    SELECT agreed_amount INTO agreed FROM tuition_plans WHERE id = pid;
    IF NOT FOUND THEN RETURN NULL; END IF;   -- plan itself was deleted

    SELECT coalesce(sum(amount), 0), count(*) INTO total, n
      FROM installments WHERE tuition_plan_id = pid;

    IF n = 0 OR total <> agreed THEN
        RAISE EXCEPTION 'Tuition plan %: installments total % but agreed amount is %', pid, total, agreed
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER installments_total_matches_plan
    AFTER INSERT OR UPDATE OR DELETE ON installments
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION check_plan_total();

CREATE CONSTRAINT TRIGGER tuition_plan_total_matches_installments
    AFTER INSERT OR UPDATE ON tuition_plans
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION check_plan_total();

