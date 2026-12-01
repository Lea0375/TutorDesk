"""TD-24: Overdue families list and family balance details.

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
from flask import abort, current_app, g, render_template

from .billing_client import BillingNotFound, BillingUnavailable, billing_get, family_path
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
    except (BillingUnavailable, BillingNotFound, psycopg.Error, KeyError, TypeError, ValueError):
        log.exception('Family balance could not be loaded')
        return unavailable()
    totals = [(c, Decimal(balance['currencies'][c]['outstanding']), Decimal(balance['currencies'][c]['overdue']))
              for c in CURRENCIES if c in balance.get('currencies', {})]
    installments = [dict(i, student=students.get(str(i['student_id'])), amount=Decimal(i['amount']),
                         allocated=Decimal(i['allocated']), remaining=Decimal(i['remaining']))
                    for i in balance.get('installments', [])]
    return page('overdue_family.html', family=family, totals=totals,
                           installments=installments, as_of=balance.get('as_of'))
