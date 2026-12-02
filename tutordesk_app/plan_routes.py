"""Tuition plan page: TD-11 (plan with installments and validation) and
TD-25 (lock tuition plans that already have payments). FR-8, FR-9, EX-4.1-4.3.

  GET  /billing/enrollments/<id>/plan   the enrollment's plan, from the Billing service
  POST /billing/enrollments/<id>/plan   save it through Billing (all checks happen there)

While no payment is allocated, Maya can change the plan. Once one is, Billing
refuses any change (code plan_has_payments): this page then shows the plan
read-only with its existing allocation and the adjustment-policy message
(EX-4.3, TC-4.4). Field errors come back from Billing and are shown next to
the field they belong to. Owner/Manager and Billing staff only.
"""
from datetime import date
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from flask import abort, current_app, g, redirect, render_template, request, url_for

from .billing_client import BillingUnavailable, billing_get, billing_post
from .center_routes import bp, require_roles
from .i18n import translate
from .overdue_routes import day, unavailable
from .statement import format_money

ROLES = ('owner_manager', 'billing_staff')
ROWS = 6                     # installment rows on the form


class PlanEnrollments:
    """The enrollment as the website knows it, limited to the signed-in center."""

    def __init__(self, url, center_id):
        self.url, self.center_id = url, UUID(str(center_id))

    def enrollment(self, enrollment_id):
        with psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5) as conn:
            return conn.execute('''SELECT e.id, e.student_id, s.family_id, f.parent_name,
                                          s.first_name || ' ' || s.last_name AS student, c.name AS class_name,
                                          e.tuition_currency::text AS currency, e.tuition_amount, e.status::text AS status,
                                          (now() AT TIME ZONE ct.timezone)::date AS today
                                     FROM enrollments e
                                     JOIN students s ON s.center_id = e.center_id AND s.id = e.student_id
                                     JOIN families f ON f.center_id = s.center_id AND f.id = s.family_id
                                     JOIN classes c ON c.center_id = e.center_id AND c.id = e.class_id
                                     JOIN centers ct ON ct.id = e.center_id
                                    WHERE e.center_id = %s AND e.id = %s''',
                                (self.center_id, enrollment_id)).fetchone()


def store():
    factory = current_app.config.get('PLAN_ENROLLMENTS_FACTORY', PlanEnrollments)
    return factory(current_app.config['DATABASE_URL'], g.staff['center_id'])


def load(identity):
    try:
        enrollment = store().enrollment(identity)
    except psycopg.Error:
        raise BillingUnavailable('website database unavailable') from None
    if enrollment is None:
        abort(404)                         # another center's enrollment, or none: Not found
    return enrollment


def blank_form(enrollment, plan):
    """The form's starting values: the current plan, or one installment of the agreed fee this month."""
    if plan:
        rows = [dict(amount=i['amount'], due_date=i['due_date']) for i in plan['installments']]
        values = dict(agreed_amount=plan['agreed_amount'], period_start=plan['period_start'],
                      period_end=plan['period_end'])
    else:
        start = enrollment['today'].replace(day=1)
        values = dict(agreed_amount=str(enrollment['tuition_amount']), period_start=start.isoformat(),
                      period_end=month_end(start).isoformat())
        rows = [dict(amount=str(enrollment['tuition_amount']), due_date=start.isoformat())]
    rows += [dict(amount='', due_date='')] * (ROWS - len(rows))
    return values, rows


def month_end(start):
    following = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return date.fromordinal(following.toordinal() - 1)


def error_text(error, currency):
    """Billing's error code -> a sentence in the interface language (Billing's own wording as fallback)."""
    code = error.get('code', '')
    if code == 'total_mismatch':
        key = 'plan.error.total_over' if error.get('direction') == 'over' else 'plan.error.total_short'
        return translate(key,
                         actual=format_money(error['actual'], currency),
                         expected=format_money(error['expected'], currency),
                         difference=format_money(error['difference'], currency))
    key = 'plan.error.' + code
    sentence = translate(key)
    return error.get('message', code) if sentence == key else sentence


def render_plan(enrollment, plan, values, rows, errors=None, row_errors=None, status=200, saved=False,
                refused=False):
    return render_template('plan.html', enrollment=enrollment, plan=plan, values=values, rows=rows,
                           errors=errors or {}, row_errors=row_errors or {}, saved=saved, refused=refused,
                           money=format_money, day=day), status


def current_plan(identity):
    plans = billing_get(g.staff, f'/enrollments/{identity}/plans').get('plans', [])
    return plans[0] if plans else None


@bp.get('/billing/enrollments/<uuid:identity>/plan')
def billing_plan(identity):
    require_roles(*ROLES)
    try:
        enrollment = load(identity)
        plan = current_plan(identity)
    except BillingUnavailable:
        return unavailable()
    values, rows = blank_form(enrollment, plan)
    return render_plan(enrollment, plan, values, rows, saved=request.args.get('saved') == '1')


@bp.post('/billing/enrollments/<uuid:identity>/plan')
def save_billing_plan(identity):
    require_roles(*ROLES)
    try:
        enrollment = load(identity)
    except BillingUnavailable:
        return unavailable()
    if enrollment['status'] != 'confirmed':
        abort(409)
    form = request.form
    values = {k: form.get(k, '').strip() for k in ('agreed_amount', 'period_start', 'period_end')}
    rows, sent, positions = [], [], []
    for n in range(min(max(int(form.get('rows', ROWS) or ROWS), ROWS), 24)):
        amount, due = form.get(f'amount_{n}', '').strip(), form.get(f'due_date_{n}', '').strip()
        rows.append(dict(amount=amount, due_date=due))
        if amount or due:                          # fully blank rows are simply unused
            positions.append(n)
            sent.append({'amount': amount, 'currency': enrollment['currency'], 'due_date': due})
    try:
        # Billing keeps its own copy of the enrollment; registering again changes nothing.
        status, answer = billing_post(g.staff, '/enrollments', {
            'enrollment_id': str(enrollment['id']), 'family_id': str(enrollment['family_id']),
            'student_id': str(enrollment['student_id']), 'currency': enrollment['currency'],
            'tuition_amount': str(enrollment['tuition_amount'])})
        if status != 201:
            raise BillingUnavailable(f'enrollment registration answered {status}')
        status, answer = billing_post(g.staff, '/tuition-plans', dict(
            enrollment_id=str(enrollment['id']), currency=enrollment['currency'],
            agreed_amount=values['agreed_amount'], period_start=values['period_start'] or None,
            period_end=values['period_end'] or None, installments=sent))
    except BillingUnavailable:
        return unavailable()
    if status == 201:
        return redirect(url_for('center.billing_plan', identity=identity, saved=1))

    errors, row_errors, refused = {}, {}, False
    for error in answer.get('errors', []):
        field = error.get('field') or 'form'
        text = error_text(error, enrollment['currency'])
        if error.get('code') == 'plan_has_payments':
            refused = True
        elif field.startswith('installments['):
            index, _, part = field[len('installments['):].partition('].')
            row = positions[int(index)] if index.isdigit() and int(index) < len(positions) else 0
            row_errors.setdefault(row, {})[part] = text
        else:
            errors[field] = text
    if refused:
        # TD-25 / TC-4.4: nothing changed; show the plan as it is, with its allocation and the policy message
        try:
            plan = answer.get('existing_plan') or current_plan(identity)
        except BillingUnavailable:
            return unavailable()
        values, rows = blank_form(enrollment, plan)
        return render_plan(enrollment, plan, values, rows, status=409, refused=True)
    try:
        plan = current_plan(identity)
    except BillingUnavailable:
        return unavailable()
    return render_plan(enrollment, plan, values, rows, errors, row_errors, status=422)
