-- =====================================================================
-- TutorDesk Billing — TD-18: Record a received payment and allocate it
-- Traces to: FR-10, UC-5 (TC-5.1, TC-5.3, TC-5.4), M1, M2, A2
--
-- record_payment(center, submission_id, form, recorded_by) — the ONE way
-- a payment is recorded. It checks everything first; if anything is wrong
-- it saves NOTHING and returns every problem with its field, e.g.
--   [{"field":"allocations[0].amount","code":"exceeds_outstanding","outstanding":"30",...}]
-- No money is transferred: TutorDesk only records what was received (M2).
--
-- form: {"family_id":"…","amount":"30","currency":"USD","channel":"whish",
--        "received_on":"2026-10-10","reference":"WH-123",
--        "allocations":[{"installment_id":"…","amount":"30"}]}
-- Amounts are TEXT on purpose: the app sends "30.00", never a float.
-- =====================================================================

CREATE FUNCTION try_uuid(t TEXT) RETURNS UUID
LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF t IS NULL OR btrim(t) = '' THEN RETURN NULL; END IF;
    RETURN btrim(t)::uuid;
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;

CREATE FUNCTION record_payment(
    p_center_id      UUID,
    p_submission_id  UUID,
    p_form           JSONB,
    p_recorded_by    TEXT DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql AS $$
DECLARE
    errors       JSONB := '[]'::jsonb;
    v_family     UUID;
    cur          currency_code;
    amt          NUMERIC;
    err          TEXT;
    v_channel    TEXT;
    v_received   DATE;
    alloc        JSONB;
    pos          BIGINT;
    f            TEXT;
    v_inst       UUID;
    a_amt        NUMERIC;
    inst         RECORD;
    outstanding  NUMERIC;
    total_alloc  NUMERIC := 0;
    allocs_ok    BOOLEAN := TRUE;
    seen         UUID[] := '{}';
    pay          payments%ROWTYPE;
BEGIN
    IF p_form IS NULL OR jsonb_typeof(p_form) <> 'object' THEN
        p_form := '{}'::jsonb;
    END IF;

    -- Submission id (FR-11). Returning the original result on a repeat is TD-19.
    IF p_submission_id IS NULL THEN
        errors := errors || field_error('submission_id', 'required', 'Missing submission id');
    ELSIF EXISTS (SELECT 1 FROM payments WHERE center_id = p_center_id AND submission_id = p_submission_id) THEN
        errors := errors || field_error('submission_id', 'duplicate_submission',
            'This payment was already recorded');
    END IF;

    -- Family: must be a family this center bills (NF-1: other centers' families are "not found")
    v_family := try_uuid(p_form ->> 'family_id');
    IF v_family IS NULL THEN
        errors := errors || field_error('family_id', 'required', 'Choose the family');
    ELSIF NOT EXISTS (SELECT 1 FROM billing_enrollments
                      WHERE center_id = p_center_id AND family_id = v_family) THEN
        errors := errors || field_error('family_id', 'not_found', 'Family not found');
        v_family := NULL;
    END IF;

    -- Currency (M1)
    IF p_form ->> 'currency' IN ('USD', 'LBP') THEN
        cur := (p_form ->> 'currency')::currency_code;
    ELSE
        errors := errors || field_error('currency', 'invalid_currency', 'Currency must be USD or LBP');
    END IF;

    -- Amount: positive, exact, right decimals (TC-5.4 negative amount)
    amt := try_numeric(p_form ->> 'amount');
    err := money_error(amt, cur);
    IF err IS NOT NULL THEN
        errors := errors || field_error('amount', err,
            CASE err WHEN 'too_many_decimals' THEN 'USD allows 2 decimals, LBP allows none'
                     ELSE 'Amount must be a number greater than 0' END);
        amt := NULL;
    END IF;

    -- Channel: Whish, OMT or cash only (M2, TC-5.4 unsupported channel)
    v_channel := lower(btrim(p_form ->> 'channel'));
    IF v_channel IS NULL OR v_channel = '' THEN
        errors := errors || field_error('channel', 'required', 'Choose how the money was received');
    ELSIF v_channel NOT IN ('cash', 'whish', 'omt') THEN
        errors := errors || field_error('channel', 'unsupported_channel',
            'Channel must be cash, Whish or OMT');
    END IF;

    -- Received date: valid, not in the future (center date, A3)
    v_received := try_date(p_form ->> 'received_on');
    IF v_received IS NULL THEN
        errors := errors || field_error('received_on',
            CASE WHEN p_form ->> 'received_on' IS NULL THEN 'required' ELSE 'invalid' END,
            'A valid received date (YYYY-MM-DD) is required');
    ELSIF v_received > center_today(p_center_id) THEN
        errors := errors || field_error('received_on', 'in_future', 'Received date cannot be in the future');
    END IF;

    -- Allocations (FR-10): only to this family's outstanding installments,
    -- same currency, never above what is outstanding.
    -- Visited in installment-id order so concurrent saves lock rows in the same order.
    IF coalesce(jsonb_typeof(p_form -> 'allocations'), 'missing') <> 'array'
       OR jsonb_array_length(p_form -> 'allocations') = 0 THEN
        errors := errors || field_error('allocations', 'required', 'Choose at least one installment to pay');
        allocs_ok := FALSE;
    ELSE
        FOR alloc, pos IN
            SELECT e, o FROM jsonb_array_elements(p_form -> 'allocations') WITH ORDINALITY AS t(e, o)
            ORDER BY e ->> 'installment_id', o
        LOOP
            f := format('allocations[%s]', pos - 1);
            v_inst := try_uuid(alloc ->> 'installment_id');

            IF v_inst IS NULL THEN
                errors := errors || field_error(f || '.installment_id', 'required', 'Choose an installment');
                allocs_ok := FALSE;
                CONTINUE;
            END IF;
            IF v_inst = ANY(seen) THEN
                errors := errors || field_error(f || '.installment_id', 'duplicate',
                    'This installment is listed twice');
                allocs_ok := FALSE;
                CONTINUE;
            END IF;
            seen := seen || v_inst;

            SELECT i.id, i.currency, i.amount, e.family_id INTO inst
              FROM installments i
              JOIN tuition_plans p       ON p.id = i.tuition_plan_id
              JOIN billing_enrollments e ON e.id = p.enrollment_id
             WHERE i.id = v_inst AND i.center_id = p_center_id
               FOR UPDATE OF i;                      -- serialize concurrent payments on it
            IF NOT FOUND THEN
                errors := errors || field_error(f || '.installment_id', 'not_found', 'Installment not found');
                allocs_ok := FALSE;
                CONTINUE;
            END IF;
            IF v_family IS NOT NULL AND inst.family_id <> v_family THEN
                errors := errors || field_error(f || '.installment_id', 'other_family',
                    'This installment belongs to another family');
                allocs_ok := FALSE;
                CONTINUE;
            END IF;
            -- TC-5.3: no conversion, no invented exchange rate
            IF cur IS NOT NULL AND inst.currency <> cur THEN
                errors := errors || field_error(f || '.installment_id', 'currency_mismatch',
                    format('Installment is in %s but the payment is in %s (no conversion)', inst.currency, cur));
                allocs_ok := FALSE;
                CONTINUE;
            END IF;

            a_amt := try_numeric(alloc ->> 'amount');
            err := money_error(a_amt, inst.currency);
            IF err IS NOT NULL THEN
                errors := errors || field_error(f || '.amount', err,
                    CASE err WHEN 'too_many_decimals' THEN 'USD allows 2 decimals, LBP allows none'
                             ELSE 'Allocated amount must be greater than 0' END);
                allocs_ok := FALSE;
                CONTINUE;
            END IF;

            SELECT inst.amount - coalesce(sum(amount), 0) INTO outstanding
              FROM payment_allocations WHERE installment_id = v_inst;
            -- TC-5.4: USD 40 on USD 30 outstanding is refused
            IF a_amt > outstanding THEN
                errors := errors || (field_error(f || '.amount', 'exceeds_outstanding',
                    format('Only %s %s is outstanding on this installment', inst.currency, outstanding))
                    || jsonb_build_object('outstanding', outstanding::text));
                allocs_ok := FALSE;
                CONTINUE;
            END IF;
            total_alloc := total_alloc + a_amt;
        END LOOP;

        IF allocs_ok AND amt IS NOT NULL AND total_alloc > amt THEN
            errors := errors || (field_error('allocations', 'exceeds_payment',
                format('Allocations total %s %s but the payment is %s %s', cur, total_alloc, cur, amt))
                || jsonb_build_object('allocated', total_alloc::text, 'payment', amt::text));
        END IF;
    END IF;

    -- Anything wrong: record NOTHING, report everything
    IF jsonb_array_length(errors) > 0 THEN
        RAISE EXCEPTION 'payment_invalid' USING ERRCODE = '22023', DETAIL = errors::text;
    END IF;

    INSERT INTO payments (center_id, submission_id, family_id, currency, amount, channel,
                          received_on, reference, recorded_by)
    VALUES (p_center_id, p_submission_id, v_family, cur, amt, v_channel::payment_channel,
            v_received, nullif(btrim(p_form ->> 'reference'), ''), p_recorded_by)
    RETURNING * INTO pay;

    INSERT INTO payment_allocations (center_id, payment_id, installment_id, currency, amount)
    SELECT p_center_id, pay.id, try_uuid(e ->> 'installment_id'), cur, try_numeric(e ->> 'amount')
      FROM jsonb_array_elements(p_form -> 'allocations') AS t(e);

    RETURN payment_receipt(p_center_id, pay.id);
END $$;

-- The saved receipt: every field, what it paid and what is left (TC-5.1)
CREATE FUNCTION payment_receipt(p_center_id UUID, p_payment_id UUID) RETURNS JSONB
LANGUAGE sql STABLE AS $$
    SELECT jsonb_build_object(
        'payment', jsonb_build_object(
            'id', p.id, 'submission_id', p.submission_id, 'family_id', p.family_id,
            'amount', p.amount::text, 'currency', p.currency, 'channel', p.channel,
            'received_on', p.received_on, 'reference', p.reference,
            'recorded_by', p.recorded_by, 'recorded_at', p.created_at),
        'allocations', coalesce((
            SELECT jsonb_agg(jsonb_build_object(
                       'installment_id', a.installment_id, 'amount', a.amount::text,
                       'installment_remaining', b.remaining::text) ORDER BY b.due_date, b.seq_no)
              FROM payment_allocations a
              JOIN installment_balances b ON b.installment_id = a.installment_id
             WHERE a.payment_id = p.id), '[]'::jsonb),
        'unallocated', (p.amount - coalesce((SELECT sum(amount) FROM payment_allocations
                                             WHERE payment_id = p.id), 0))::text)
      FROM payments p
     WHERE p.id = p_payment_id AND p.center_id = p_center_id;
$$;

