"""TD-21 fee statement and TD-28 statement in the family's language, printable.

Registered on TD-5's `center` blueprint: sign-in required, center from the server
session only, no-store caching. Billing roles only (same as TD-5's billing pages).
"""
import logging
import psycopg
from flask import abort, current_app, g, render_template, request
from .center_routes import bp, require_roles
from .i18n import LANGUAGES, current_language, text_direction, translate
from .statement import build_statement, format_date, format_money, isolate, parse_period
from .statement_store import StatementStore

BILLING_ROLES = ('owner_manager', 'billing_staff')
log = logging.getLogger(__name__)


def statement_store():
    factory = current_app.config.get('STATEMENT_STORE_FACTORY')
    if factory is None:
        # Money figures come from the Billing service once it is configured (BILLING_URL).
        from .billing_client import billing_configured
        from .billing_stores import BillingStatementStore
        factory = BillingStatementStore if billing_configured() else StatementStore
    return factory(current_app.config['DATABASE_URL'], g.staff['center_id'])


def statement_language(family):
    """TD-28: the family's stored language. A staff choice may override it for this view;
    with no stored preference, the interface language is used and the page says so."""
    chosen = request.args.get('language', '')
    if chosen in LANGUAGES:
        return chosen, False
    if family['preferred_language'] in LANGUAGES:
        return family['preferred_language'], False
    return current_language(), True


def unavailable(family_id):
    # TC-6.4: never fall back to an older statement. Show Unavailable with no figures.
    return render_template('statement_unavailable.html', family_id=family_id), 503


@bp.get('/families/<uuid:identity>/statement')
def family_statement(identity):
    require_roles(*BILLING_ROLES)
    try:
        store = statement_store()
        center = store.center_today()
        start, end, valid = parse_period(request.args.get('from'), request.args.get('to'), center['today'])
        data = store.statement_data(identity, start, end)
        if data is None:
            abort(404)
        statement = build_statement(data['installments'], data['allocations'], data['earlier'])
    except (psycopg.Error, OSError, ValueError, KeyError, TypeError):
        log.exception('Statement could not be loaded')
        return unavailable(identity)
    language, defaulted = statement_language(data['family'])

    def st(key, **values):
        return translate(key, language=language, **values)

    return render_template('statement.html', st=st, statement=statement, family=data['family'], center=center,
                           start=start, end=end, valid_period=valid, language=language,
                           direction=text_direction(language), language_defaulted=defaulted,
                           money=format_money, day=format_date, iso=isolate)
