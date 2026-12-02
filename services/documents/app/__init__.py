"""TutorDesk Documents service: the parent notice log (Sandro's TD-29).

The website prepares a notice's wording (in the family's language, from Billing's
figures or the upcoming lessons) and shows the pages. This service owns the saved
notices: it keeps each one, scoped to its center, and moves it from Draft to Sent
exactly once, recording who sent it and when.

Every request carries a short sign-in token (HS256, shared TUTORDESK_JWT_SECRET).
The center comes from that token, never from the request body or URL.
"""
import os
import uuid

from flask import Flask, g, request
import psycopg
from psycopg.rows import dict_row

from .auth import require_role
from .database import connect

ALL_ROLES = ('owner', 'manager', 'billing', 'attendance')
ROLES_BY_KIND = {'fee': ('owner', 'manager', 'billing'),          # same rules as the website (TD-29)
                 'lesson': ('owner', 'manager', 'attendance')}
LANGUAGES = ('ar', 'fr', 'en')
COLUMNS = '''id, family_id, kind::text AS kind, language::text AS language, recipient_name, recipient_phone,
             recipient_email, body, status::text AS status, created_by, sent_by, created_at, sent_at'''


def as_json(row):
    return {k: (v.isoformat() if hasattr(v, 'isoformat') else str(v) if isinstance(v, uuid.UUID) else v)
            for k, v in row.items()}


def error(field, code, message, status=422):
    return {'errors': [{'field': field, 'code': code, 'message': message}]}, status


def create_app(database_url=None, jwt_secret=None):
    app = Flask(__name__)
    app.config['DATABASE_URL'] = database_url or os.environ['DATABASE_URL']
    app.config['JWT_SECRET'] = jwt_secret or os.environ['TUTORDESK_JWT_SECRET']
    if len(app.config['JWT_SECRET']) < 32:
        raise RuntimeError('TUTORDESK_JWT_SECRET must be at least 32 characters')

    def db():
        return connect(app.config['DATABASE_URL'], row_factory=dict_row)

    def parse_uuid(value):
        try:
            return uuid.UUID(str(value))
        except (ValueError, TypeError):
            return None

    def find(conn, family, notice):
        return conn.execute(f'SELECT {COLUMNS} FROM parent_notices WHERE center_id = %s AND family_id = %s AND id = %s',
                            (g.center_id, family, notice)).fetchone()

    @app.after_request
    def no_store(response):
        response.headers['Cache-Control'] = 'no-store'      # notices hold names and contact details
        return response

    @app.get('/health/ready')
    def ready():
        try:
            with db() as conn:
                conn.execute('SELECT 1')
            return {'status': 'ready'}
        except psycopg.Error:
            return {'status': 'database unavailable'}, 503

    # A family's notices, newest first
    @app.get('/families/<family_id>/notices')
    @require_role(*ALL_ROLES)
    def list_notices(family_id):
        family = parse_uuid(family_id)
        if family is None:
            return {'error': 'not found'}, 404
        with db() as conn:
            rows = conn.execute(f'''SELECT {COLUMNS} FROM parent_notices WHERE center_id = %s AND family_id = %s
                                    ORDER BY created_at DESC, id''', (g.center_id, family)).fetchall()
        return {'notices': [as_json(r) for r in rows if g.role in ROLES_BY_KIND[r['kind']]]}

    @app.get('/families/<family_id>/notices/<notice_id>')
    @require_role(*ALL_ROLES)
    def get_notice(family_id, notice_id):
        family, notice = parse_uuid(family_id), parse_uuid(notice_id)
        if family is None or notice is None:
            return {'error': 'not found'}, 404
        with db() as conn:
            row = find(conn, family, notice)
        if row and g.role not in ROLES_BY_KIND[row['kind']]:
            return {'error':'your role cannot do this'},403
        return (as_json(row), 200) if row else ({'error': 'not found'}, 404)

    # Save a prepared notice as a Draft. The recipient comes from the family's saved profile (sent by the website).
    @app.post('/families/<family_id>/notices')
    @require_role(*ALL_ROLES)
    def create_notice(family_id):
        family = parse_uuid(family_id)
        if family is None:
            return {'error': 'not found'}, 404
        b = request.get_json(silent=True)
        b = b if isinstance(b, dict) else {}
        kind = b.get('kind')
        if kind not in ROLES_BY_KIND:
            return error('kind', 'invalid', 'Choose a fee or lesson notice')
        if g.role not in ROLES_BY_KIND[kind]:
            return {'error': 'your role cannot do this'}, 403
        if b.get('language') not in LANGUAGES:
            return error('language', 'invalid', 'The notice language must be ar, fr or en')
        body = str(b.get('body') or '').replace('\r\n', '\n').strip()
        if not body or len(body) > 4000:
            return error('body', 'text_required', 'The notice text is required (up to 4000 characters)')
        name = str(b.get('recipient_name') or '').strip()
        phone = str(b.get('recipient_phone') or '').strip() or None
        email = str(b.get('recipient_email') or '').strip() or None
        if not name:
            return error('recipient_name', 'required', 'The recipient name is required')
        if not phone and not email:
            return error('recipient', 'no_contact', 'The family has no phone or email')   # EX-7.1
        try:
            with db() as conn:
                row = conn.execute(f'''INSERT INTO parent_notices (center_id, family_id, kind, language, recipient_name,
                                              recipient_phone, recipient_email, body, created_by)
                                       VALUES (%s, %s, %s::notice_kind, %s::language_code, %s, %s, %s, %s, %s)
                                       RETURNING {COLUMNS}''',
                                   (g.center_id, family, kind, b['language'], name, phone, email, body,
                                    parse_uuid(g.staff_id))).fetchone()
        except psycopg.errors.CheckViolation:
            return error(None, 'rule_violation', 'This notice breaks a notice rule')
        except psycopg.errors.NotNullViolation:
            return {'error': 'sign-in required'}, 401              # token without a staff id
        return as_json(row), 201

    # Draft -> Sent, once. A second click answers "already sent" and changes nothing.
    @app.post('/families/<family_id>/notices/<notice_id>/sent')
    @require_role(*ALL_ROLES)
    def mark_sent(family_id, notice_id):
        family, notice = parse_uuid(family_id), parse_uuid(notice_id)
        if family is None or notice is None:
            return {'error': 'not found'}, 404
        if parse_uuid(g.staff_id) is None:
            return {'error': 'sign-in required'}, 401              # the sender must be a known staff member
        with db() as conn:
            row = find(conn, family, notice)
            if row is None:
                return {'error': 'not found'}, 404
            if g.role not in ROLES_BY_KIND[row['kind']]:
                return {'error': 'your role cannot do this'}, 403
            sent = conn.execute(f'''UPDATE parent_notices SET status = 'sent', sent_at = now(), sent_by = %s,
                                           updated_at = now()
                                     WHERE center_id = %s AND family_id = %s AND id = %s AND status = 'draft'
                                 RETURNING {COLUMNS}''', (parse_uuid(g.staff_id), g.center_id, family, notice)).fetchone()
        return {'result': 'sent' if sent else 'already_sent', 'notice': as_json(sent or row)}

    return app

