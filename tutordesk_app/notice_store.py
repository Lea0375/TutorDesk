"""TD-29 notice queries. Every query is bound to the signed-in center (TD-5 rule)."""
from uuid import UUID
import psycopg
from psycopg.rows import dict_row

NOTICE_COLUMNS = '''n.id,n.family_id,n.kind::text AS kind,n.language::text AS language,n.recipient_name,
    n.recipient_phone,n.recipient_email,n.body,n.status::text AS status,n.created_at,n.sent_at'''


class NoticeStore:
    def __init__(self, url, center_id):
        self.url = url
        self._center_id = UUID(str(center_id))

    @property
    def center_id(self):
        return self._center_id

    def connect(self):
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

    def family(self, family_id):
        from .service_client import configured,call
        if configured('ACADEMIC'):
            return call('ACADEMIC','/v1/notices/family',{'args':[family_id]})
        with self.connect() as conn:
            return conn.execute('''SELECT f.id,f.parent_name,f.phone,f.email,f.preferred_language::text AS preferred_language,
                    c.name AS center_name,c.timezone
                FROM families f JOIN centers c ON c.id=f.center_id
                WHERE f.center_id=%s AND f.id=%s''', (self.center_id, family_id)).fetchone()

    def fee_balances(self, family_id):
        with self.connect() as conn:
            return conn.execute('''SELECT currency::text AS currency,sum(remaining) AS remaining,
                    sum(CASE WHEN is_overdue THEN remaining ELSE 0 END) AS overdue
                FROM installment_balances WHERE center_id=%s AND family_id=%s AND remaining>0
                GROUP BY currency''', (self.center_id, family_id)).fetchall()

    def upcoming_lessons(self, family_id, days=14):
        from .service_client import configured,call
        if configured('ACADEMIC'):
            return call('ACADEMIC','/v1/notices/upcoming_lessons',{'args':[family_id,days]})
        with self.connect() as conn:
            return conn.execute('''SELECT s.first_name AS student,c.name AS class_name,
                    o.starts_at AT TIME ZONE ce.timezone AS local_start
                FROM enrollments e
                JOIN students s ON s.center_id=e.center_id AND s.id=e.student_id
                JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id
                JOIN class_occurrences o ON o.center_id=c.center_id AND o.class_id=c.id
                JOIN centers ce ON ce.id=e.center_id
                WHERE e.center_id=%s AND s.family_id=%s AND e.status='confirmed' AND o.status='scheduled'
                  AND o.starts_at>=now() AND o.starts_at<now()+make_interval(days=>%s)
                ORDER BY o.starts_at,s.first_name LIMIT 20''', (self.center_id, family_id, days)).fetchall()

    def notices(self, family_id):
        with self.connect() as conn:
            return conn.execute(f'''SELECT {NOTICE_COLUMNS} FROM parent_notices n
                WHERE n.center_id=%s AND n.family_id=%s ORDER BY n.created_at DESC,n.id''',
                (self.center_id, family_id)).fetchall()

    def notice(self, family_id, notice_id):
        with self.connect() as conn:
            return conn.execute(f'''SELECT {NOTICE_COLUMNS} FROM parent_notices n
                WHERE n.center_id=%s AND n.family_id=%s AND n.id=%s''',
                (self.center_id, family_id, notice_id)).fetchone()

    def create_draft(self, family, kind, language, body, staff_id):
        # Recipient is copied from the saved family profile, never from the form.
        with self.connect() as conn:
            return conn.execute('''INSERT INTO parent_notices
                    (center_id,family_id,kind,language,recipient_name,recipient_phone,recipient_email,body,created_by)
                VALUES (%s,%s,%s::notice_kind,%s::language_code,%s,%s,%s,%s,%s) RETURNING id''',
                (self.center_id, family['id'], kind, language, family['parent_name'], family['phone'] or None,
                 family['email'] or None, body, staff_id)).fetchone()['id']

    def mark_sent(self, family_id, notice_id, staff_id):
        """Draft -> Sent once. Returns 'sent', 'already_sent' or None (not found)."""
        with self.connect() as conn:
            row = conn.execute('''UPDATE parent_notices SET status='sent',sent_at=now(),sent_by=%s,updated_at=now()
                WHERE center_id=%s AND family_id=%s AND id=%s AND status='draft' RETURNING id''',
                (staff_id, self.center_id, family_id, notice_id)).fetchone()
            if row:
                return 'sent'
            exists = conn.execute('''SELECT 1 FROM parent_notices WHERE center_id=%s AND family_id=%s AND id=%s''',
                                  (self.center_id, family_id, notice_id)).fetchone()
            return 'already_sent' if exists else None
