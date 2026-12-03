"""TutorDesk Billing service: tuition plans, payments and balances.

Every request carries a sign-in token from the Identity service. The center
comes from that token, never from the request body or URL (NF-1).
"""
from datetime import date
import json
import os
import uuid

from flask import Flask, g, jsonify, request
import psycopg
from psycopg import errors as pgerr
from psycopg.types.json import Jsonb

from .auth import require_role
from .database import connect

BILLING_ROLES = ('owner', 'manager', 'billing')


def create_app(database_url=None, jwt_secret=None):
    app = Flask(__name__)
    app.config['DATABASE_URL'] = database_url or os.environ['DATABASE_URL']
    app.config['JWT_SECRET'] = jwt_secret or os.environ['TUTORDESK_JWT_SECRET']
    if len(app.config['JWT_SECRET']) < 32:
        raise RuntimeError('TUTORDESK_JWT_SECRET must be at least 32 characters')

    @app.errorhandler(psycopg.Error)
    def database_unavailable(error):
        app.logger.warning('Billing database request failed; SQLSTATE=%s',getattr(error,'sqlstate',None))
        return {'error':'Billing database temporarily unavailable'},503

    def db():
        return connect(app.config['DATABASE_URL'])

    def call(sql, params):
        """Run one database function in its own transaction; map its errors to HTTP."""
        try:
            with db() as conn:
                return conn.execute(sql, params).fetchone()[0], 200
        except pgerr.InvalidParameterValue as exc:          # our functions' field errors
            return {'errors': json.loads(exc.diag.message_detail or '[]')}, 422
        except pgerr.CheckViolation:
            return {'errors': [{'field': None, 'code': 'rule_violation',
                                'message': 'This change breaks a billing rule'}]}, 422
        except pgerr.UniqueViolation:                       # backstop: never reached via record_payment
            return {'errors': [{'field': 'submission_id', 'code': 'busy',
                                'message': 'This save is already in progress, please refresh'}]}, 409
        except pgerr.DeadlockDetected:
            return {'errors': [{'field': None, 'code': 'busy',
                                'message': 'Someone saved at the same moment, please try again'}]}, 409

    def body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def parse_uuid(value):
        try:
            return uuid.UUID(str(value))
        except (ValueError, TypeError):
            return None

    @app.get('/health/ready')
    def ready():
        try:
            with db() as conn:
                conn.execute('SELECT 1')
            return {'status': 'ready'}
        except psycopg.Error:
            return {'status': 'database unavailable'}, 503

    # Called by the Academic service when an enrollment is confirmed: Billing keeps
    # the copy it needs (family, student, agreed fee and currency).
    @app.post('/enrollments')
    @require_role(*BILLING_ROLES)
    def register_enrollment():
        b = body()
        ids = {k: parse_uuid(b.get(k)) for k in ('enrollment_id', 'family_id', 'student_id')}
        bad = [k for k, v in ids.items() if v is None]
        if b.get('currency') not in ('USD', 'LBP'):
            bad.append('currency')
        if b.get('tuition_amount') in (None, ''):
            bad.append('tuition_amount')
        if bad:
            return {'errors': [{'field': f, 'code': 'required', 'message': f'{f} is missing or invalid'}
                               for f in bad]}, 422
        try:
            with db() as conn:
                conn.execute('''INSERT INTO billing_enrollments
                                  (id, center_id, family_id, student_id, tuition_currency, tuition_amount)
                                VALUES (%s, %s, %s, %s, %s, %s)
                                ON CONFLICT (id) DO NOTHING''',
                             (ids['enrollment_id'], g.center_id, ids['family_id'], ids['student_id'],
                              b['currency'], str(b['tuition_amount'])))
        except (pgerr.CheckViolation, pgerr.InvalidTextRepresentation):
            return {'errors': [{'field': 'tuition_amount', 'code': 'invalid',
                                'message': 'Tuition must be positive, USD 2 decimals, LBP none'}]}, 422
        return {'enrollment_id': str(ids['enrollment_id'])}, 201

    # TD-11: save a tuition plan with its installments
    @app.post('/tuition-plans')
    @require_role(*BILLING_ROLES)
    def save_plan():
        b = body()
        result, status = call(
            'SELECT save_tuition_plan(%s, %s, %s, %s, %s, %s, %s)',
            (g.center_id, parse_uuid(b.get('enrollment_id')), b.get('currency'),
             None if b.get('agreed_amount') is None else str(b.get('agreed_amount')),
             b.get('period_start'), b.get('period_end'), Jsonb(b.get('installments'))))
        if status != 200:
            # TD-25 / EX-4.3: a paid plan is never overwritten; say why and show what it holds.
            locked = [e for e in result.get('errors', []) if e.get('code') == 'plan_has_payments']
            if locked and parse_uuid(b.get('enrollment_id')):
                locked[0]['message'] = ('This plan already has payments allocated, so its installments cannot be '
                                        'changed. Refunds and corrections follow the agreed adjustment policy.')
                with db() as conn:
                    plans = conn.execute('SELECT enrollment_plans(%s, %s)',
                                         (g.center_id, parse_uuid(b.get('enrollment_id')))).fetchone()[0]['plans']
                result['existing_plan'] = next((p for p in plans if p['period_start'] == b.get('period_start')), None)
            return result, status
        return {'tuition_plan_id': str(result)}, 201

    # TD-25: an enrollment's plans, their installments and allocations, and whether each is locked
    @app.get('/enrollments/<enrollment_id>/plans')
    @require_role(*BILLING_ROLES)
    def enrollment_plans(enrollment_id):
        eid = parse_uuid(enrollment_id)
        if eid is None:
            return {'error': 'not found'}, 404
        with db() as conn:
            return conn.execute('SELECT enrollment_plans(%s, %s)', (g.center_id, eid)).fetchone()[0]

    # TD-18: record a received payment and allocate it
    @app.post('/payments')
    @require_role(*BILLING_ROLES)
    def record_payment():
        b = body()
        submission = parse_uuid(b.get('submission_id'))
        form = {k: (str(v) if k in ('amount',) and v is not None else v) for k, v in b.items()}
        for a in form.get('allocations') or []:
            if isinstance(a, dict) and a.get('amount') is not None:
                a['amount'] = str(a['amount'])
        result, status = call('SELECT record_payment(%s, %s, %s, %s)',
                              (g.center_id, submission, Jsonb(form), g.staff_id))
        if status != 200:
            return result, status
        # TD-19: 201 = recorded now; 200 = this submission was already recorded,
        # here is the original receipt (nothing new was created).
        return result, (201 if result.get('created') else 200)

    @app.get('/payments/<payment_id>')
    @require_role(*BILLING_ROLES)
    def get_payment(payment_id):
        pid = parse_uuid(payment_id)
        if pid is None:
            return {'error': 'not found'}, 404
        with db() as conn:
            receipt = conn.execute('SELECT payment_receipt(%s, %s)', (g.center_id, pid)).fetchone()[0]
        return (receipt, 200) if receipt else ({'error': 'not found'}, 404)

    def parse_as_of():
        """?as_of=YYYY-MM-DD, or None for today in Beirut. Returns (date or None, error response or None)."""
        as_of = request.args.get('as_of')
        if as_of is None:
            return None, None
        try:
            return date.fromisoformat(as_of), None
        except ValueError:
            return None, ({'errors': [{'field': 'as_of', 'code': 'invalid',
                                       'message': 'Date must be YYYY-MM-DD'}]}, 422)

    @app.after_request
    def no_caching(response):
        # Balances change with every payment: never let a browser or proxy show an old one (NF-7)
        if request.path.startswith(('/overdue-families', '/family-balances', '/families/', '/enrollments/')):
            response.headers['Cache-Control'] = 'no-store'
        return response

    # TD-24: families with overdue balances, oldest first (FR-14, TC-6.1, TC-6.2).
    # Details of one family: GET /families/<id>/balance (TD-20).
    @app.get('/overdue-families')
    @require_role(*BILLING_ROLES)
    def overdue_families():
        as_of, error = parse_as_of()
        if error:
            return error
        with db() as conn:
            return conn.execute('SELECT overdue_families(%s, %s)', (g.center_id, as_of)).fetchone()[0]

    # Every billed family's balance, per currency (the website's "Billing" page).
    @app.get('/family-balances')
    @require_role(*BILLING_ROLES)
    def family_balances():
        as_of, error = parse_as_of()
        if error:
            return error
        with db() as conn:
            return conn.execute('SELECT family_balances(%s, %s)', (g.center_id, as_of)).fetchone()[0]

    # Fee statement data for a period (website TD-21/TD-28): ?from=YYYY-MM-DD&to=YYYY-MM-DD
    @app.get('/families/<family_id>/statement')
    @require_role(*BILLING_ROLES)
    def family_statement(family_id):
        fid = parse_uuid(family_id)
        if fid is None:
            return {'error': 'not found'}, 404
        try:
            start = date.fromisoformat(request.args.get('from', ''))
            end = date.fromisoformat(request.args.get('to', ''))
        except ValueError:
            return {'errors': [{'field': 'from/to', 'code': 'invalid',
                                'message': 'Period must be from=YYYY-MM-DD&to=YYYY-MM-DD'}]}, 422
        if end < start:
            return {'errors': [{'field': 'to', 'code': 'before_start',
                                'message': 'The period ends before it starts'}]}, 422
        with db() as conn:
            return conn.execute('SELECT family_statement(%s, %s, %s, %s)', (g.center_id, fid, start, end)).fetchone()[0]

    # TD-20: what a family owes and what is overdue, per currency (FR-12, A3).
    # ?as_of=YYYY-MM-DD shows the balance as it was on that date; default: today in Beirut.
    @app.get('/families/<family_id>/balance')
    @require_role(*BILLING_ROLES)
    def family_balance(family_id):
        fid = parse_uuid(family_id)
        if fid is None:
            return {'error': 'not found'}, 404
        as_of, error = parse_as_of()
        if error:
            return error
        with db() as conn:
            balance = conn.execute('SELECT family_balance(%s, %s, %s)', (g.center_id, fid, as_of)).fetchone()[0]
        return balance

    # A family's installments with what is left on each (FR-12)
    @app.get('/families/<family_id>/installments')
    @require_role(*BILLING_ROLES)
    def family_installments(family_id):
        fid = parse_uuid(family_id)
        if fid is None:
            return {'error': 'not found'}, 404
        with db() as conn:
            rows = conn.execute(
                '''SELECT installment_id, enrollment_id, seq_no, currency, amount, due_date,
                          allocated, remaining
                     FROM installment_balances
                    WHERE center_id = %s AND family_id = %s
                    ORDER BY due_date, seq_no''', (g.center_id, fid)).fetchall()
        return jsonify([{'installment_id': str(r[0]), 'enrollment_id': str(r[1]), 'seq_no': r[2],
                         'currency': r[3], 'amount': str(r[4]), 'due_date': r[5].isoformat(),
                         'allocated': str(r[6]), 'remaining': str(r[7])} for r in rows])

    return app
