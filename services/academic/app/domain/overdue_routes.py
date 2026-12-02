from uuid import UUID
import psycopg
from psycopg.rows import dict_row
from ..database import connect

class OverdueNames:
    """Names and contacts from the website's records, always limited to the signed-in center."""

    def __init__(self, url, center_id):
        self.url = url
        self.center_id = UUID(str(center_id))

    def connect(self):
        return connect(self.url, row_factory=dict_row, connect_timeout=5)

    def families(self, ids):
        if not ids:
            return {}
        with self.connect() as conn:
            rows = conn.execute('''SELECT id, parent_name, phone, email FROM families
                                    WHERE center_id = %s AND id = ANY(%s)''',
                                (self.center_id, [UUID(str(i)) for i in ids])).fetchall()
        return {str(row['id']): row for row in rows}

    def all_families(self):
        with self.connect() as conn:
            return conn.execute('''SELECT id, parent_name FROM families WHERE center_id = %s
                                   ORDER BY parent_name, id''', (self.center_id,)).fetchall()

    def enrollments(self, family_id):
        """A family's enrollments with student, class and agreed tuition (for the Tuition plan links)."""
        with self.connect() as conn:
            return conn.execute('''SELECT e.id, s.first_name || ' ' || s.last_name AS student, c.name AS class_name,
                                          e.tuition_currency::text AS currency, e.tuition_amount, e.status::text AS status
                                     FROM enrollments e
                                     JOIN students s ON s.center_id = e.center_id AND s.id = e.student_id
                                     JOIN classes c ON c.center_id = e.center_id AND c.id = e.class_id
                                    WHERE e.center_id = %s AND s.family_id = %s
                                    ORDER BY e.status, s.first_name, c.name''', (self.center_id, UUID(str(family_id)))).fetchall()

    def family(self, family_id):
        return self.families([family_id]).get(str(family_id))

    def students(self, ids):
        if not ids:
            return {}
        with self.connect() as conn:
            rows = conn.execute('''SELECT id, first_name || ' ' || last_name AS name FROM students
                                    WHERE center_id = %s AND id = ANY(%s)''',
                                (self.center_id, [UUID(str(i)) for i in ids])).fetchall()
        return {str(row['id']): row['name'] for row in rows}
