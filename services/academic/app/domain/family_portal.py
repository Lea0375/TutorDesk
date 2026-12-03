from uuid import UUID
import psycopg
from psycopg.rows import dict_row
from ..database import connect

class FamilyPortalStore:
    """Every query is bound to BOTH the family's center and the family itself."""
    def __init__(self, url, center_id, family_id):
        self.url = url
        self.center_id = UUID(str(center_id))
        self.family_id = UUID(str(family_id))

    def connect(self):
        return connect(self.url, row_factory=dict_row, connect_timeout=5)

    def children(self):
        with self.connect() as conn:
            return conn.execute('''SELECT id,first_name,last_name FROM students
                WHERE center_id=%s AND family_id=%s AND archived_at IS NULL ORDER BY first_name,last_name,id''',
                (self.center_id, self.family_id)).fetchall()

    def enrollments(self, student_id=None, enrollment_id=None):
        query = '''SELECT e.id,e.student_id,c.name AS class_name,c.weekday,c.start_time,c.end_time
            FROM enrollments e
            JOIN students s ON s.center_id=e.center_id AND s.id=e.student_id
            JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id
            WHERE e.center_id=%s AND s.family_id=%s AND e.status='confirmed\''''
        params = [self.center_id, self.family_id]
        if student_id is not None:
            query += ' AND e.student_id=%s'
            params.append(student_id)
        if enrollment_id is not None:
            query += ' AND e.id=%s'
            params.append(enrollment_id)
        with self.connect() as conn:
            return conn.execute(query + ' ORDER BY c.weekday,c.start_time,c.name,e.id', params).fetchall()
