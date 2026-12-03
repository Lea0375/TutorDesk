"""TD-13 family profile queries. Same rule as TD-5: every query is bound to the
center taken from the signed-in staff session, never from the browser."""
from uuid import UUID
import psycopg
from ..database import connect
from psycopg.rows import dict_row


class FamilyStore:
    def __init__(self, url, center_id):
        self.url = url
        self._center_id = UUID(str(center_id))

    @property
    def center_id(self):
        return self._center_id

    def connect(self):
        return connect(self.url, row_factory=dict_row, connect_timeout=5)

    def families_overview(self):
        with self.connect() as conn:
            return conn.execute('''SELECT f.id,f.parent_name,f.phone,f.email,f.preferred_language::text AS preferred_language,
                    count(s.id) AS children
                FROM families f LEFT JOIN students s ON s.center_id=f.center_id AND s.family_id=f.id
                WHERE f.center_id=%s AND f.archived_at IS NULL
                GROUP BY f.id,f.parent_name,f.phone,f.email,f.preferred_language
                ORDER BY lower(f.parent_name),f.id''', (self.center_id,)).fetchall()

    def family_profile(self, identity):
        with self.connect() as conn:
            family = conn.execute('''SELECT id,parent_name,phone,email,preferred_language::text AS preferred_language
                FROM families WHERE center_id=%s AND id=%s''', (self.center_id, identity)).fetchone()
            if family is None:
                return None
            children = conn.execute('''SELECT id,first_name,last_name FROM students
                WHERE center_id=%s AND family_id=%s ORDER BY last_name,first_name,id''',
                (self.center_id, identity)).fetchall()
            return {'family': family, 'children': children}

    def save_family_profile(self, identity, values):
        # NULL preferred_language means "Not set"; the enum still rejects anything but ar/fr/en.
        with self.connect() as conn:
            return conn.execute('''UPDATE families
                SET parent_name=%s,phone=%s,email=%s,preferred_language=%s::language_code
                WHERE center_id=%s AND id=%s
                RETURNING id,parent_name,phone,email,preferred_language::text AS preferred_language''',
                (values['parent_name'], values['phone'], values['email'], values['preferred_language'],
                 self.center_id, identity)).fetchone()
