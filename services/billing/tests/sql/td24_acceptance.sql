-- =====================================================================
-- TD-24 acceptance tests (FR-14, NF-7, TC-6.1, TC-6.2). Run after the Billing migrations:
--   psql "$DATABASE_URL" -P pager=off -v ON_ERROR_STOP=1 -f tests/sql/td24_acceptance.sql
-- Runs in a transaction that is rolled back: leaves no data behind.
-- =====================================================================
BEGIN;

CREATE FUNCTION pg_temp.expect_eq(label TEXT, got TEXT, want TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAIL  %  — got %, want %', label, got, want; END IF;
    RAISE NOTICE 'PASS  %  (= %)', label, got;
END $$;

CREATE FUNCTION pg_temp.list(on_day DATE) RETURNS JSONB LANGUAGE sql AS $$
    SELECT overdue_families('00000000-0000-0000-0000-00000000000a', on_day);
$$;
CREATE FUNCTION pg_temp.fam(on_day DATE, fam TEXT) RETURNS JSONB LANGUAGE sql AS $$
    SELECT f FROM jsonb_array_elements(pg_temp.list(on_day) -> 'families') f WHERE f->>'family_id' = fam;
$$;

-- Family F: the spec example (USD 60 due 10 Oct + USD 40 due 25 Oct, USD 30 paid on 10 Oct)
-- Family G: USD 20 due 5 Oct and LBP 1,000,000 due 8 Oct, nothing paid
-- Family H: everything paid. Family B: Center B, overdue.
INSERT INTO billing_enrollments (id, center_id, family_id, student_id, tuition_currency, tuition_amount) VALUES
  ('0000000a-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000501','USD',100),
  ('0000000a-0000-0000-0000-000000000e02','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f02','0000000a-0000-0000-0000-000000000502','USD',20),
  ('0000000a-0000-0000-0000-000000000e03','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f02','0000000a-0000-0000-0000-000000000503','LBP',1000000),
  ('0000000a-0000-0000-0000-000000000e04','00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f03','0000000a-0000-0000-0000-000000000504','USD',50),
  ('0000000b-0000-0000-0000-000000000e01','00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000f01','0000000b-0000-0000-0000-000000000501','USD',100);
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"60","currency":"USD","due_date":"2026-10-10"},{"amount":"40","currency":"USD","due_date":"2026-10-25"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e02','USD','20','2026-10-01','2026-10-31',
  '[{"amount":"20","currency":"USD","due_date":"2026-10-05"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e03','LBP','1000000','2026-10-01','2026-10-31',
  '[{"amount":"1000000","currency":"LBP","due_date":"2026-10-08"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000e04','USD','50','2026-10-01','2026-10-31',
  '[{"amount":"50","currency":"USD","due_date":"2026-10-03"}]');
SELECT save_tuition_plan('00000000-0000-0000-0000-00000000000b','0000000b-0000-0000-0000-000000000e01','USD','100','2026-10-01','2026-10-31',
  '[{"amount":"100","currency":"USD","due_date":"2026-10-01"}]');

CREATE FUNCTION pg_temp.pay(fam TEXT, enr TEXT, amount TEXT, on_day TEXT) RETURNS VOID LANGUAGE sql AS $$
    SELECT record_payment('00000000-0000-0000-0000-00000000000a', gen_random_uuid(),
      jsonb_build_object('family_id', fam, 'amount', amount, 'currency', 'USD', 'channel', 'whish',
        'received_on', on_day, 'allocations', jsonb_build_array(jsonb_build_object('installment_id',
          (SELECT installment_id FROM installment_balances WHERE enrollment_id = enr::uuid ORDER BY seq_no LIMIT 1),
          'amount', amount))), 'maya');
    SELECT;
$$;
SELECT pg_temp.pay('0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000e01','30','2026-10-10');
SELECT pg_temp.pay('0000000a-0000-0000-0000-000000000f03','0000000a-0000-0000-0000-000000000e04','50','2026-10-02');

-- =====================================================================
-- TC-6.1  On 11 Oct, the overdue view shows family F with USD 30 overdue
-- =====================================================================
SELECT pg_temp.expect_eq('TC-6.1 family F shows USD 30 overdue',
  pg_temp.fam('2026-10-11','0000000a-0000-0000-0000-000000000f01') -> 'overdue' ->> 'USD', '30');
SELECT pg_temp.expect_eq('TC-6.1 ...and USD 70 outstanding in its details',
  pg_temp.fam('2026-10-11','0000000a-0000-0000-0000-000000000f01') -> 'outstanding' ->> 'USD', '70');
SELECT pg_temp.expect_eq('Family details (TD-20) agree with the list',
  family_balance('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','2026-10-11') -> 'currencies' -> 'USD' ->> 'overdue', '30');

-- =====================================================================
-- Who is on the list, in what order, with what
-- =====================================================================
SELECT pg_temp.expect_eq('Oldest overdue first: G (5 Oct) before F (10 Oct); paid-up H not listed',
  (SELECT string_agg(f->>'family_id', ', ' ORDER BY ord)
     FROM jsonb_array_elements(pg_temp.list('2026-10-11') -> 'families') WITH ORDINALITY AS t(f, ord)),
  '0000000a-0000-0000-0000-000000000f02, 0000000a-0000-0000-0000-000000000f01');
SELECT pg_temp.expect_eq('USD and LBP shown separately, never added (EX-6.2)',
  (pg_temp.fam('2026-10-11','0000000a-0000-0000-0000-000000000f02') -> 'overdue')::text, '{"LBP": "1000000", "USD": "20"}');
SELECT pg_temp.expect_eq('Overdue installment count and oldest date',
  (pg_temp.fam('2026-10-11','0000000a-0000-0000-0000-000000000f02') ->> 'overdue_installments') || ' since ' ||
  (pg_temp.fam('2026-10-11','0000000a-0000-0000-0000-000000000f02') ->> 'oldest_overdue_due_date'), '2 since 2026-10-05');
SELECT pg_temp.expect_eq('NF-1 Center B family never appears for Center A',
  (SELECT count(*)::text FROM jsonb_array_elements(pg_temp.list('2026-10-11') -> 'families') f
    WHERE f->>'family_id' LIKE '0000000b%'), '0');
SELECT pg_temp.expect_eq('No message while families are overdue', pg_temp.list('2026-10-11') ->> 'message', NULL);

-- =====================================================================
-- TC-6.2  No overdue installments: the view shows "No overdue balances"
-- =====================================================================
SELECT pg_temp.expect_eq('TC-6.2 on 4 Oct nothing is overdue yet', (pg_temp.list('2026-10-04') -> 'families')::text, '[]');
SELECT pg_temp.expect_eq('TC-6.2 message shown', pg_temp.list('2026-10-04') ->> 'message', 'No overdue balances');

-- =====================================================================
-- NF-7  A newly confirmed payment is reflected on the next refresh
-- =====================================================================
SELECT pg_temp.pay('0000000a-0000-0000-0000-000000000f01','0000000a-0000-0000-0000-000000000e01','30','2026-10-11');
SELECT pg_temp.expect_eq('NF-7 family F leaves the list once its overdue USD 30 is paid',
  coalesce(pg_temp.fam('2026-10-11','0000000a-0000-0000-0000-000000000f01')::text, 'not listed'), 'not listed');
SELECT pg_temp.expect_eq('NF-7 family F details now show USD 40 outstanding, 0 overdue',
  (family_balance('00000000-0000-0000-0000-00000000000a','0000000a-0000-0000-0000-000000000f01','2026-10-11') -> 'currencies' -> 'USD')::text,
  '{"overdue": "0", "outstanding": "40"}');

DO $$ BEGIN RAISE NOTICE '=== ALL TD-24 TESTS PASSED ==='; END $$;
ROLLBACK;
