from uuid import UUID
import psycopg
from psycopg.rows import dict_row
from ..database import connect

class PlanEnrollments:
    """The enrollment as the website knows it, limited to the signed-in center."""

    def __init__(self, url, center_id):
        self.url, self.center_id = url, UUID(str(center_id))

    def enrollment(self, enrollment_id):
        with connect(self.url, row_factory=dict_row, connect_timeout=5) as conn:
            return conn.execute('''SELECT e.id, e.student_id, s.family_id, f.parent_name,
                                          s.first_name || ' ' || s.last_name AS student, c.name AS class_name,
                                          e.tuition_currency::text AS currency, e.tuition_amount, e.status::text AS status,
                                          (now() AT TIME ZONE ct.timezone)::date AS today
                                     FROM enrollments e
                                     JOIN students s ON s.center_id = e.center_id AND s.id = e.student_id
                                     JOIN families f ON f.center_id = s.center_id AND f.id = s.family_id
                                     JOIN classes c ON c.center_id = e.center_id AND c.id = e.class_id
                                     JOIN center_settings ct ON ct.id = e.center_id
                                    WHERE e.center_id = %s AND e.id = %s''',
                                (self.center_id, enrollment_id)).fetchone()
