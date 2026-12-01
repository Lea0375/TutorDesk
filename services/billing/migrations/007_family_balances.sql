-- =====================================================================
-- TutorDesk Billing — Family balances list (website "Billing" page)
-- Traces to: FR-12, A3 (same rule as TD-20 and TD-24)
--
-- family_balances(center, as_of): every family of the center that has
-- installments, with PER CURRENCY what is still owed and what is overdue
-- (never added or converted). Families with nothing billed are not listed;
-- the website shows them with zero. Calculated on every call, never stored.
-- =====================================================================

CREATE FUNCTION family_balances(p_center_id UUID, p_as_of DATE DEFAULT NULL)
RETURNS JSONB LANGUAGE sql STABLE AS $$
    WITH per AS (
        SELECT family_id, currency,
               sum(remaining)                                         AS outstanding,
               coalesce(sum(remaining) FILTER (WHERE is_overdue), 0) AS overdue
          FROM center_installment_status(p_center_id, p_as_of)
         GROUP BY family_id, currency),
    fam AS (
        SELECT family_id,
               jsonb_object_agg(currency, jsonb_build_object('outstanding', outstanding::text,
                                                             'overdue', overdue::text)) AS currencies
          FROM per GROUP BY family_id)
    SELECT jsonb_build_object(
        'as_of', coalesce(p_as_of, center_today(p_center_id)),
        'families', coalesce((SELECT jsonb_agg(jsonb_build_object('family_id', family_id, 'currencies', currencies)
                                               ORDER BY family_id) FROM fam), '[]'::jsonb));
$$;
