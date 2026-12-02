"""TD-24: Overdue families list and family balance details,
plus the "Billing" page's family balances when the Billing service is configured.

The numbers come from the Billing service (services/billing): GET /overdue-families
and GET /families/<id>/balance, which apply TD-20's rule (remaining > 0 and due
date before today's date in Beirut). Billing knows families only by id, so this
page adds the names, phone and students from the website's own records.

Registered on TD-5's `center` blueprint: sign-in required, center taken only from
the server session, no-store caching. Owner/Manager and Billing staff only.
If Billing cannot answer, the page says so and shows no figures (never old ones).
"""
import logging
from datetime import date
from decimal import Decimal
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from flask import abort, current_app, g, render_template, url_for

from .billing_client import BillingNotFound, BillingUnavailable, billing_configured, billing_get, family_path
from .center_routes import bp, require_roles
from .statement import format_money

BILLING_ROLES = ('owner_manager', 'billing_staff')
CURRENCIES = ('USD', 'LBP')          # fixed display order; amounts are never added across them
log = logging.getLogger(__name__)


class OverdueNames:
    """Names and contacts from the website's records, always limited to the signed-in center."""

    def __init__(self, url, center_id):
        self.url = url
        self.center_id = UUID(str(center_id))

    def connect(self):
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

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


def names():
    factory = current_app.config.get('OVERDUE_NAMES_FACTORY', OverdueNames)
    return factory(current_app.config['DATABASE_URL'], g.staff['center_id'])


def amounts(by_currency):
    """{'USD': '30'} -> [('USD', Decimal('30'))] in fixed currency order, zero amounts left out."""
    by_currency = by_currency or {}
    return [(c, Decimal(by_currency[c])) for c in CURRENCIES if Decimal(by_currency.get(c) or 0) > 0]


def day(value):
    """'2026-10-11' -> '11/10/2026', the date format of the statements (TD-28)."""
    return date.fromisoformat(str(value)[:10]).strftime('%d/%m/%Y') if value else ''


def page(template, **values):
    return render_template(template, day=day, money=format_money, **values)


@bp.errorhandler(BillingUnavailable)
def billing_unavailable_anywhere(_error):
    # Any signed-in page that needs Billing (e.g. a fee notice) says so, with no figures.
    log.exception('Billing service unavailable')
    return unavailable()


@bp.errorhandler(BillingNotFound)
def billing_not_found_anywhere(_error):
    abort(404)


def billing_service_on():
    """The Billing page takes money data from the Billing service once BILLING_URL is configured.
    Without it (older setups, unit tests) TD-5's page keeps reading the website's own tables."""
    return billing_configured()


def unavailable():
    return render_template('overdue_unavailable.html'), 503


@bp.get('/billing/overdue')
def billing_overdue():
    require_roles(*BILLING_ROLES)
    try:
        data = billing_get(g.staff, '/overdue-families')
        known = names().families([f['family_id'] for f in data.get('families', [])])
    except (BillingUnavailable, BillingNotFound, psycopg.Error, KeyError, TypeError, ValueError):
        log.exception('Overdue list could not be loaded')
        return unavailable()
    rows = [dict(family_id=f['family_id'], family=known.get(str(f['family_id'])),
                 overdue=amounts(f.get('overdue')), outstanding=amounts(f.get('outstanding')),
                 count=f.get('overdue_installments'), since=f.get('oldest_overdue_due_date'))
            for f in data.get('families', [])]
    return page('overdue.html', rows=rows, as_of=data.get('as_of'))


@bp.get('/billing/overdue/<uuid:identity>')
def billing_overdue_details(identity):
    require_roles(*BILLING_ROLES)
    return balance_details_page(identity, back='overdue')


def balance_details_page(identity, back):
    """One family's balance from Billing. back: 'overdue' or 'balances' (which list to return to)."""
    try:
        family = names().family(identity)
    except psycopg.Error:
        log.exception('Family could not be loaded')
        return unavailable()
    if family is None:
        abort(404)            # another center's family, or none at all: Not found
    try:
        balance = billing_get(g.staff, family_path(identity, 'balance'))
        students = names().students({i['student_id'] for i in balance.get('installments', [])})
        enrollments = names().enrollments(identity)
    except (BillingUnavailable, BillingNotFound, psycopg.Error, KeyError, TypeError, ValueError):
        log.exception('Family balance could not be loaded')
        return unavailable()
    totals = [(c, Decimal(balance['currencies'][c]['outstanding']), Decimal(balance['currencies'][c]['overdue']))
              for c in CURRENCIES if c in balance.get('currencies', {})]
    installments = [dict(i, student=students.get(str(i['student_id'])), amount=Decimal(i['amount']),
                         allocated=Decimal(i['allocated']), remaining=Decimal(i['remaining']))
                    for i in balance.get('installments', [])]
    back_link = (url_for('center.billing'), 'overdue.back_balances') if back == 'balances' else \
        (url_for('center.billing_overdue'), 'overdue.back')
    return page('overdue_family.html', family=family, totals=totals, installments=installments,
                as_of=balance.get('as_of'), back_link=back_link, enrollments=enrollments)


def balances_page():
    """The Billing page: every family of the center, balances from Billing (zero when nothing is billed)."""
    try:
        data = billing_get(g.staff, '/family-balances')
        families = names().all_families()
    except (BillingUnavailable, BillingNotFound, psycopg.Error, KeyError, TypeError, ValueError):
        log.exception('Family balances could not be loaded')
        return unavailable()
    billed = {str(f['family_id']): f.get('currencies', {}) for f in data.get('families', [])}

    def value(family_id, currency, kind):
        return Decimal(billed.get(str(family_id), {}).get(currency, {}).get(kind) or 0)

    rows = [dict(id=f['id'], parent_name=f['parent_name'],
                 usd_remaining=value(f['id'], 'USD', 'outstanding'), lbp_remaining=value(f['id'], 'LBP', 'outstanding'),
                 usd_overdue=value(f['id'], 'USD', 'overdue'), lbp_overdue=value(f['id'], 'LBP', 'overdue'))
            for f in families]
    return render_template('billing.html', families=rows)
