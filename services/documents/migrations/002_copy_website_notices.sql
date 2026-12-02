-- One-time move: notices saved by the website before this service existed are copied
-- here, so nothing disappears when the website switches to the Documents service.
-- Does nothing when there is no older table (a new database, or the tests).
DO $$
BEGIN
    IF current_schema() <> 'public' AND to_regclass('public.parent_notices') IS NOT NULL THEN
        INSERT INTO parent_notices (id, center_id, family_id, kind, language, recipient_name, recipient_phone,
                                    recipient_email, body, status, created_by, sent_by, sent_at, created_at, updated_at)
        SELECT id, center_id, family_id, kind::text::notice_kind, language::text::language_code, recipient_name,
               recipient_phone, recipient_email, body, status::text::notice_status, created_by, sent_by, sent_at,
               created_at, updated_at
          FROM public.parent_notices
        ON CONFLICT (id) DO NOTHING;
    END IF;
END $$;
