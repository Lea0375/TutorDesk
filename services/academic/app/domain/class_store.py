"""TD-6 class queries. Same rule as TD-5: every query is bound to the center taken
from the signed-in staff session, never from the browser.

Validation lives in ONE place: the database function create_class()
(db/migrations/007_create_class.sql). This module passes the raw form to it and
turns its field errors into a Python exception the screen can show.
"""
import json
from uuid import UUID
import psycopg
from ..database import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

FORM_FIELDS = ('name', 'subject', 'level', 'bac_track', 'exam_period', 'max_enrollment',
               'weekday', 'start_time', 'end_time', 'start_date', 'end_date')
# Without an end date, this many weekly sessions are scheduled (about one semester).
DEFAULT_WEEKS = 16
MAX_SESSIONS = 60


class ClassFormError(Exception):
    """create_class() rejected the form. `fields` maps field name -> error code."""
    def __init__(self, fields):
        super().__init__('class_invalid')
        self.fields = fields


def parse_class_errors(detail):
    """[{"field":..,"code":..}] from the database -> {field: code} (first code per field)."""
    try:
        items = json.loads(detail or '[]')
    except ValueError:
        items = []
    fields = {}
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and item.get('field'):
            fields.setdefault(item['field'], item.get('code') or 'invalid')
    return fields or {'form': 'invalid'}


class ClassStore:
    def __init__(self, url, center_id):
        self.url = url
        self._center_id = UUID(str(center_id))

    @property
    def center_id(self):
        return self._center_id

    def connect(self):
        return connect(self.url, row_factory=dict_row, connect_timeout=5)

    def create_class(self, submission_id, form):
        """Save a class and its weekly sessions in one transaction.

        Returns (class_row, created). created is False when this submission was
        already saved earlier (EX-2.3 lost reply): the existing class comes back,
        nothing is duplicated.
        """
        # A browser sends an empty box as "". Leave it out so create_class() reports
        # "required" (missing) rather than "invalid" (typed wrong).
        values = {key: str(form[key]).strip() for key in FORM_FIELDS
                  if form.get(key) is not None and str(form[key]).strip() != ''}
        try:
            with self.connect() as conn:
                result = conn.execute('SELECT td17_create_class(%s,%s,%s) AS r',
                                      (self.center_id, submission_id, Jsonb(values))).fetchone()['r']
                saved = result['class']
                if result['created']:
                    self._schedule_sessions(conn, UUID(saved['id']))
        except psycopg.errors.InvalidParameterValue as exc:
            if str(exc.diag.message_primary) == 'class_invalid':
                raise ClassFormError(parse_class_errors(exc.diag.message_detail)) from None
            raise
        return self.get_class(UUID(saved['id'])), bool(result['created'])

    def _schedule_sessions(self, conn, class_id):
        # Weekly sessions on the class's weekday, in the center's own timezone (A3).
        conn.execute('''INSERT INTO class_occurrences (center_id, class_id, starts_at, ends_at)
            SELECT c.center_id, c.id,
                   (d::date + c.start_time) AT TIME ZONE ctr.timezone,
                   (d::date + c.end_time) AT TIME ZONE ctr.timezone
            FROM classes c
            JOIN center_settings ctr ON ctr.id = c.center_id
            CROSS JOIN LATERAL generate_series(c.start_date,
                     coalesce(c.end_date, c.start_date + %s * 7 - 1), interval '1 day') AS d
            WHERE c.center_id = %s AND c.id = %s AND extract(dow FROM d) = c.weekday
            ORDER BY d LIMIT %s
            ON CONFLICT (class_id, starts_at) DO NOTHING''',
            (DEFAULT_WEEKS, self.center_id, class_id, MAX_SESSIONS))

    def list_classes(self):
        with self.connect() as conn:
            return conn.execute('''SELECT c.id, c.name, c.subject, c.level, c.bac_track::text AS bac_track,
                    c.exam_period, c.max_enrollment, c.weekday, c.start_time, c.end_time,
                    c.start_date, c.end_date, count(o.id) AS sessions
                FROM classes c
                LEFT JOIN class_occurrences o ON o.center_id = c.center_id AND o.class_id = c.id
                WHERE c.center_id = %s AND c.archived_at IS NULL
                GROUP BY c.id
                ORDER BY lower(c.name), c.id''', (self.center_id,)).fetchall()

    def get_class(self, identity):
        with self.connect() as conn:
            return conn.execute('''SELECT c.id, c.name, c.subject, c.level, c.bac_track::text AS bac_track,
                    c.exam_period, c.max_enrollment, c.weekday, c.start_time, c.end_time,
                    c.start_date, c.end_date,
                    (SELECT count(*) FROM class_occurrences o
                      WHERE o.center_id = c.center_id AND o.class_id = c.id) AS sessions
                FROM classes c WHERE c.center_id = %s AND c.id = %s''',
                (self.center_id, identity)).fetchone()
