"""TD-16 queries bound to the authenticated center. Booking is one DB transaction."""
from uuid import UUID
import psycopg
from ..database import connect
from psycopg.rows import dict_row


class MakeupStore:
    def __init__(self, url, center_id):
        self.url = url
        self.center_id = UUID(str(center_id))

    def connect(self):
        return connect(self.url, row_factory=dict_row, connect_timeout=5)

    def absences(self):
        with self.connect() as conn:
            return conn.execute('''SELECT a.id,s.first_name,s.last_name,c.name AS class_name,o.starts_at,
                    latest.status AS makeup_status,latest.id AS makeup_id
                FROM attendance a
                JOIN students s ON s.center_id=a.center_id AND s.id=a.student_id
                JOIN class_occurrences o ON o.center_id=a.center_id AND o.id=a.occurrence_id
                JOIN classes c ON c.center_id=o.center_id AND c.id=o.class_id
                LEFT JOIN LATERAL (SELECT m.status,m.id FROM makeups m
                    WHERE m.center_id=a.center_id AND m.missed_attendance_id=a.id
                    ORDER BY CASE m.status WHEN 'completed' THEN 0 WHEN 'booked' THEN 1 WHEN 'pending' THEN 2 ELSE 3 END,
                        m.created_at DESC,m.id LIMIT 1) latest ON true
                WHERE a.center_id=%s AND a.status='absent' ORDER BY o.starts_at DESC,a.id''',
                (self.center_id,)).fetchall()

    def details(self, absence):
        with self.connect() as conn:
            row = conn.execute('''SELECT a.id,a.student_id,s.first_name,s.last_name,c.name AS class_name,o.starts_at
                FROM attendance a JOIN students s ON s.center_id=a.center_id AND s.id=a.student_id
                JOIN class_occurrences o ON o.center_id=a.center_id AND o.id=a.occurrence_id
                JOIN classes c ON c.center_id=o.center_id AND c.id=o.class_id
                WHERE a.center_id=%s AND a.id=%s AND a.status='absent' ''', (self.center_id, absence)).fetchone()
            if row is None:
                return None
            history = conn.execute('''SELECT m.id,m.status,c.name AS class_name,o.starts_at
                FROM makeups m LEFT JOIN class_occurrences o ON o.center_id=m.center_id AND o.id=m.makeup_occurrence_id
                LEFT JOIN classes c ON c.center_id=o.center_id AND c.id=o.class_id
                WHERE m.center_id=%s AND m.missed_attendance_id=%s ORDER BY m.created_at,m.id''',
                (self.center_id, absence)).fetchall()
            candidates = conn.execute('SELECT * FROM td16_makeup_candidates(%s,%s)',
                                      (self.center_id, absence)).fetchall()
            return dict(absence=row, history=history, candidates=candidates)

    def book(self, absence, destination):
        with self.connect() as conn:
            return conn.execute('SELECT * FROM td16_book_makeup(%s,%s,%s)',
                                (self.center_id, absence, destination)).fetchone()
