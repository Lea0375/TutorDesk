"""TD-14 lesson roster and TD-15 attendance history (Michael). FR-5, FR-7, EX-3.1, NF-4.

Every query is bound to the center of the signed-in staff member (TD-5 rule).

Who is on a lesson's roster:
  * students with a confirmed enrollment in the class that covers the lesson date
    (same rule as TD-8 availability: enrolled_on <= lesson date <= ended_on), and
  * students booked into this lesson as a makeup (TD-16, status booked or completed).

An absence that has any makeup record linked to it cannot change status: the TD-3
foreign key makeups -> attendance(center_id, id, status) is ON UPDATE RESTRICT. Those
rows are shown as locked and saving leaves them Absent instead of failing.
"""
from uuid import UUID, uuid4
import psycopg
from ..database import connect
from psycopg.rows import dict_row

STATUSES = ('unmarked', 'present', 'absent')

# TD-32 practice roster: made-up names only, never real students.
PRACTICE_CLASS = 'Practice roster (usability test)'
PRACTICE_FAMILY = 'Practice family (test data)'
PRACTICE_STUDENTS = [('Rami', 'Khoury'), ('Lara', 'Haddad'), ('Karim', 'Saad'), ('Yara', 'Nassar'), ('Elie', 'Azar'),
                     ('Maya', 'Fares'), ('Joe', 'Hanna'), ('Nour', 'Daher'), ('Lea', 'Gemayel'), ('Omar', 'Hijazi'),
                     ('Sara', 'Mansour'), ('Tony', 'Abboud'), ('Rita', 'Khalil'), ('Ziad', 'Saliba'), ('Hala', 'Rizk'),
                     ('Fadi', 'Moussa'), ('Dana', 'Ghanem'), ('Ali', 'Hamdan'), ('Mira', 'Aoun'), ('Paul', 'Karam')]

# Roster for one occurrence. %(c)s = center, %(o)s = occurrence.
ROSTER_SQL = '''
WITH occ AS (
    SELECT o.id, o.class_id, o.starts_at, ctr.timezone,
           (o.starts_at AT TIME ZONE ctr.timezone)::date AS lesson_date
    FROM class_occurrences o JOIN center_settings ctr ON ctr.id = o.center_id
    WHERE o.center_id = %(c)s AND o.id = %(o)s
), people AS (
    SELECT e.student_id, false AS makeup_guest
    FROM enrollments e JOIN occ ON e.class_id = occ.class_id
    WHERE e.center_id = %(c)s AND e.status = 'confirmed'
      AND e.enrolled_on <= occ.lesson_date
      AND (e.ended_on IS NULL OR e.ended_on >= occ.lesson_date)
    UNION
    SELECT a.student_id, true AS makeup_guest
    FROM makeups m
    JOIN attendance a ON a.center_id = m.center_id AND a.id = m.missed_attendance_id
    WHERE m.center_id = %(c)s AND m.makeup_occurrence_id = %(o)s AND m.status IN ('booked', 'completed')
)
SELECT DISTINCT ON (s.id) s.id AS student_id, s.first_name, s.last_name, p.makeup_guest,
       a.id AS attendance_id, coalesce(a.status, 'unmarked')::text AS status,
       EXISTS (SELECT 1 FROM makeups m WHERE m.center_id = %(c)s AND m.missed_attendance_id = a.id) AS locked,
       (SELECT m.status::text FROM makeups m WHERE m.center_id = %(c)s AND m.missed_attendance_id = a.id
         ORDER BY CASE m.status WHEN 'completed' THEN 0 WHEN 'booked' THEN 1 WHEN 'pending' THEN 2 ELSE 3 END,
                  m.created_at DESC LIMIT 1) AS makeup_status
FROM people p
JOIN students s ON s.center_id = %(c)s AND s.id = p.student_id
LEFT JOIN attendance a ON a.center_id = %(c)s AND a.occurrence_id = %(o)s AND a.student_id = s.id
ORDER BY s.id, p.makeup_guest
'''


class RosterError(Exception):
    """The submitted roster does not match the lesson (unknown student or status)."""


class AttendanceStore:
    def __init__(self, url, center_id):
        self.url = url
        self.center_id = UUID(str(center_id))

    def connect(self):
        return connect(self.url, row_factory=dict_row, connect_timeout=5)

    # ---------- lesson list

    def sessions(self, days_back=14, days_ahead=14):
        """Lessons around today with roster size and how many are marked."""
        with self.connect() as conn:
            return conn.execute('''
                SELECT o.id AS occurrence_id, c.name AS class_name, c.subject, o.starts_at, ctr.timezone,
                       (o.starts_at AT TIME ZONE ctr.timezone)::date AS lesson_date,
                       ((SELECT count(*) FROM enrollments e
                          WHERE e.center_id = o.center_id AND e.class_id = o.class_id AND e.status = 'confirmed'
                            AND e.enrolled_on <= (o.starts_at AT TIME ZONE ctr.timezone)::date
                            AND (e.ended_on IS NULL OR e.ended_on >= (o.starts_at AT TIME ZONE ctr.timezone)::date))
                        + (SELECT count(*) FROM makeups m
                            WHERE m.center_id = o.center_id AND m.makeup_occurrence_id = o.id
                              AND m.status IN ('booked', 'completed'))) AS roster_size,
                       (SELECT count(*) FROM attendance a
                         WHERE a.center_id = o.center_id AND a.occurrence_id = o.id AND a.status <> 'unmarked') AS marked
                FROM class_occurrences o
                JOIN classes c ON c.center_id = o.center_id AND c.id = o.class_id
                JOIN center_settings ctr ON ctr.id = o.center_id
                WHERE o.center_id = %s AND o.status <> 'cancelled'
                  AND (o.starts_at AT TIME ZONE ctr.timezone)::date
                      BETWEEN (now() AT TIME ZONE ctr.timezone)::date - %s
                          AND (now() AT TIME ZONE ctr.timezone)::date + %s
                ORDER BY o.starts_at, lower(c.name), o.id''',
                (self.center_id, days_back, days_ahead)).fetchall()

    # ---------- TD-14 roster

    def lesson(self, occurrence):
        with self.connect() as conn:
            head = conn.execute('''SELECT o.id AS occurrence_id, o.starts_at, o.status::text AS status, ctr.timezone,
                    c.id AS class_id, c.name AS class_name, c.subject, c.level, c.max_enrollment
                FROM class_occurrences o JOIN classes c ON c.center_id = o.center_id AND c.id = o.class_id
                JOIN center_settings ctr ON ctr.id = o.center_id
                WHERE o.center_id = %s AND o.id = %s''', (self.center_id, occurrence)).fetchone()
            if head is None:
                return None
            roster = conn.execute(ROSTER_SQL, {'c': self.center_id, 'o': occurrence}).fetchall()
        roster.sort(key=lambda r: (r['makeup_guest'], r['last_name'].lower(), r['first_name'].lower()))
        return dict(lesson=head, roster=roster)

    def save(self, occurrence, marks, staff_id):
        """Save the whole roster in one transaction.

        marks: {student_id (UUID): 'unmarked' | 'present' | 'absent'}; students left out stay as they are.
        Returns counts. Raises RosterError if a student is not on this lesson's roster or a status
        is unknown, and LookupError if the lesson is not in this center. Nothing is saved on error.
        """
        for status in marks.values():
            if status not in STATUSES:
                raise RosterError('status')
        with self.connect() as conn:
            # Serialises two staff saving the same lesson at once.
            found = conn.execute('SELECT id FROM class_occurrences WHERE center_id = %s AND id = %s FOR UPDATE',
                                 (self.center_id, occurrence)).fetchone()
            if found is None:
                raise LookupError('occurrence')
            roster = {r['student_id']: r for r in conn.execute(ROSTER_SQL, {'c': self.center_id, 'o': occurrence})}
            if not set(marks) <= set(roster):
                raise RosterError('student')
            kept_locked = 0
            for student, status in marks.items():
                row = roster[student]
                if row['locked']:
                    kept_locked += status != 'absent'
                    continue                      # linked to a makeup: stays Absent (TD-3 rule)
                conn.execute('''INSERT INTO attendance (center_id, occurrence_id, student_id, status, recorded_by, recorded_at)
                    VALUES (%s, %s, %s, %s, %s, now())
                    ON CONFLICT (occurrence_id, student_id) DO UPDATE
                        SET status = EXCLUDED.status, recorded_by = EXCLUDED.recorded_by,
                            recorded_at = now(), updated_at = now()
                        WHERE attendance.status IS DISTINCT FROM EXCLUDED.status''',
                    (self.center_id, occurrence, student, status, staff_id))
            final = conn.execute(ROSTER_SQL, {'c': self.center_id, 'o': occurrence}).fetchall()
        counts = {s: sum(r['status'] == s for r in final) for s in STATUSES}
        counts['locked_kept'] = kept_locked
        return counts

    # ---------- TD-32 usability test: a 20-student practice roster

    def practice_roster(self, class_store):
        """Make (or reset) a practice class with 20 made-up students and a lesson today.

        Used for the TD-32 usability test (NF-4: a first-time tester marks a 20-student
        roster in under 60 seconds). Running it again clears the practice marks so the
        next tester starts from an all-Unmarked roster. Returns today's occurrence id.
        """
        with self.connect() as conn:
            today = conn.execute('SELECT (now() AT TIME ZONE timezone)::date AS d FROM center_settings WHERE id = %s',
                                 (self.center_id,)).fetchone()['d']
            found = conn.execute('SELECT id FROM classes WHERE center_id = %s AND name = %s',
                                 (self.center_id, PRACTICE_CLASS)).fetchone()
        if found is None:
            made, _ = class_store.create_class(uuid4(), dict(
                name=PRACTICE_CLASS, subject='Biology', level='Grade 12', bac_track='life_sciences',
                exam_period='first_session', max_enrollment='20', start_time='16:00', end_time='17:00',
                weekday=str((today.weekday() + 1) % 7), start_date=today.isoformat(), end_date=''))
            class_id = UUID(str(made['id']))
            with self.connect() as conn:
                family = conn.execute("INSERT INTO families (center_id, parent_name, phone, preferred_language) "
                                      "VALUES (%s, %s, '70000000', 'en') RETURNING id",
                                      (self.center_id, PRACTICE_FAMILY)).fetchone()['id']
                for first, last in PRACTICE_STUDENTS:
                    sid = conn.execute('INSERT INTO students (center_id, family_id, first_name, last_name) '
                                       'VALUES (%s, %s, %s, %s) RETURNING id',
                                       (self.center_id, family, first, last)).fetchone()['id']
                    conn.execute("INSERT INTO enrollments (center_id, class_id, student_id, enrolled_on, "
                                 "tuition_currency, tuition_amount) VALUES (%s, %s, %s, %s, 'USD', 1)",
                                 (self.center_id, class_id, sid, today))
        else:
            class_id = found['id']
        with self.connect() as conn:
            lesson = conn.execute('''SELECT o.id FROM class_occurrences o JOIN center_settings ctr ON ctr.id = o.center_id
                WHERE o.center_id = %s AND o.class_id = %s AND o.status <> 'cancelled'
                  AND (o.starts_at AT TIME ZONE ctr.timezone)::date >= %s
                ORDER BY o.starts_at LIMIT 1''', (self.center_id, class_id, today)).fetchone()
            if lesson is None:
                return None
            # Fresh start for the next tester. Absences linked to a makeup are left alone.
            conn.execute('''DELETE FROM attendance a WHERE a.center_id = %s AND a.occurrence_id = %s
                AND NOT EXISTS (SELECT 1 FROM makeups m WHERE m.center_id = a.center_id AND m.missed_attendance_id = a.id)''',
                         (self.center_id, lesson['id']))
        return lesson['id']

    # ---------- TD-15 history

    def history(self, student):
        """Every lesson the student was expected at, newest first, with each absence's makeup."""
        with self.connect() as conn:
            person = conn.execute('''SELECT s.id, s.first_name, s.last_name, s.family_id, f.parent_name
                FROM students s LEFT JOIN families f ON f.center_id = s.center_id AND f.id = s.family_id
                WHERE s.center_id = %s AND s.id = %s''', (self.center_id, student)).fetchone()
            if person is None:
                return None
            rows = conn.execute('''
                WITH expected AS (
                    SELECT o.id AS occurrence_id, false AS makeup_guest
                    FROM enrollments e
                    JOIN class_occurrences o ON o.center_id = e.center_id AND o.class_id = e.class_id
                    JOIN center_settings ctr ON ctr.id = o.center_id
                    WHERE e.center_id = %(c)s AND e.student_id = %(s)s AND e.status = 'confirmed'
                      AND e.enrolled_on <= (o.starts_at AT TIME ZONE ctr.timezone)::date
                      AND (e.ended_on IS NULL OR e.ended_on >= (o.starts_at AT TIME ZONE ctr.timezone)::date)
                      AND o.status <> 'cancelled'
                      AND (o.starts_at <= now() + interval '1 day'
                           OR EXISTS (SELECT 1 FROM attendance r WHERE r.center_id = o.center_id
                                      AND r.occurrence_id = o.id AND r.student_id = e.student_id))
                    UNION
                    SELECT m.makeup_occurrence_id, true
                    FROM makeups m JOIN attendance a ON a.center_id = m.center_id AND a.id = m.missed_attendance_id
                    WHERE m.center_id = %(c)s AND a.student_id = %(s)s AND m.status IN ('booked', 'completed')
                      AND m.makeup_occurrence_id IS NOT NULL
                )
                SELECT DISTINCT ON (x.occurrence_id) x.occurrence_id, x.makeup_guest, o.starts_at, ctr.timezone,
                       c.name AS class_name, a.id AS attendance_id, coalesce(a.status, 'unmarked')::text AS status,
                       mk.status::text AS makeup_status, mo.starts_at AS makeup_starts_at, mc.name AS makeup_class
                FROM expected x
                JOIN class_occurrences o ON o.center_id = %(c)s AND o.id = x.occurrence_id
                JOIN classes c ON c.center_id = o.center_id AND c.id = o.class_id
                JOIN center_settings ctr ON ctr.id = o.center_id
                LEFT JOIN attendance a ON a.center_id = %(c)s AND a.occurrence_id = o.id AND a.student_id = %(s)s
                LEFT JOIN LATERAL (SELECT m.status, m.makeup_occurrence_id FROM makeups m
                    WHERE m.center_id = %(c)s AND m.missed_attendance_id = a.id
                    ORDER BY CASE m.status WHEN 'completed' THEN 0 WHEN 'booked' THEN 1 WHEN 'pending' THEN 2 ELSE 3 END,
                             m.created_at DESC LIMIT 1) mk ON true
                LEFT JOIN class_occurrences mo ON mo.center_id = %(c)s AND mo.id = mk.makeup_occurrence_id
                LEFT JOIN classes mc ON mc.center_id = mo.center_id AND mc.id = mo.class_id
                ORDER BY x.occurrence_id, x.makeup_guest''', {'c': self.center_id, 's': student}).fetchall()
        rows.sort(key=lambda r: r['starts_at'], reverse=True)
        summary = {s: sum(r['status'] == s for r in rows) for s in STATUSES}
        return dict(student=person, lessons=rows, summary=summary)
