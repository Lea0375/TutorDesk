"""TD-29 parent notices: generate, review, copy or share, mark Sent.

Registered on TD-5's `center` blueprint: sign-in required, center from the server
session only, CSRF on every POST, no-store caching.
"""
from urllib.parse import quote
from flask import abort, current_app, g, redirect, render_template, request, url_for
from .center_routes import bp, require_roles
from .i18n import translate
from .notice_store import NoticeStore
from .notices import KINDS, ROLES_BY_KIND, NoticeBlocked, blocking_reasons, clean_body, compose
from .statement import format_date

ALL_ROLES = ('owner_manager', 'attendance_staff', 'billing_staff')
DONE_MESSAGES = {'saved': 'notice.saved', 'sent': 'notice.marked_sent', 'already': 'notice.already_sent'}


def notice_store():
    factory = current_app.config.get('NOTICE_STORE_FACTORY')
    if factory is None:
        # Fee notice amounts come from the Billing service once it is configured (BILLING_URL).
        from .billing_client import billing_configured
        from .billing_stores import BillingNoticeStore
        from .documents_client import documents_configured
        from .documents_store import documents_notice_store
        # The notice log lives in the Documents service once it is configured (DOCUMENTS_URL).
        if documents_configured():
            factory = documents_notice_store
        else:
            factory = BillingNoticeStore if billing_configured() else NoticeStore
    return factory(current_app.config['DATABASE_URL'], g.staff['center_id'])


def messages(reasons):
    """Turn (key, values) reasons into interface-language sentences."""
    out = []
    for key, values in reasons:
        if key == 'notice.missing_template':
            out.append(translate(key, name=translate('language_name.' + values['language_code'])))
        else:
            out.append(translate(key, **values))
    return out


def load_family(store, identity):
    family = store.family(identity)
    if family is None:
        abort(404)
    return family


def kind_from(value):
    if value not in KINDS:
        abort(404)
    require_roles(*ROLES_BY_KIND[value])
    return value


def notice_data(store, kind, identity):
    return store.fee_balances(identity) if kind == 'fee' else store.upcoming_lessons(identity)


@bp.get('/families/<uuid:identity>/notices')
def family_notices(identity):
    require_roles(*ALL_ROLES)
    store = notice_store()
    family = load_family(store, identity)
    kinds = [kind for kind in KINDS if g.staff['access_role'] in ROLES_BY_KIND[kind]]
    return render_template('notices.html', family=family, notices=[n for n in store.notices(identity) if g.staff['access_role'] in ROLES_BY_KIND[n['kind']]], kinds=kinds,
                           day=format_date)


@bp.route('/families/<uuid:identity>/notices/new/<kind>', methods=['GET', 'POST'])
def new_notice(identity, kind):
    kind = kind_from(kind)
    store = notice_store()
    family = load_family(store, identity)
    try:
        language, generated = compose(kind, family, family['center_name'], notice_data(store, kind, identity))
    except NoticeBlocked as blocked:
        return render_template('notice_blocked.html', family=family, kind=kind,
                               reasons=messages(blocked.reasons)), 409
    body, error = generated, None
    if request.method == 'POST':
        body = clean_body(request.form.get('body'))
        if body is None:
            body, error = request.form.get('body', '')[:4000], 'notice.error.text_required'
        else:
            notice_id = store.create_draft(family, kind, language, body, g.staff['id'])
            return redirect(url_for('center.notice_detail', identity=identity, notice_id=notice_id, done='saved'))
    return render_template('notice_review.html', family=family, kind=kind, language=language, body=body,
                           error=error), 422 if error else 200


@bp.get('/families/<uuid:identity>/notices/<uuid:notice_id>')
def notice_detail(identity, notice_id):
    require_roles(*ALL_ROLES)
    store = notice_store()
    family = load_family(store, identity)
    notice = store.notice(identity, notice_id)
    if notice is None:
        abort(404)
    require_roles(*ROLES_BY_KIND[notice['kind']])
    can_send = g.staff['access_role'] in ROLES_BY_KIND[notice['kind']]
    mailto = None
    if notice['recipient_email']:
        mailto = 'mailto:' + quote(notice['recipient_email'], safe='@.') + '?body=' + quote(notice['body'])
    return render_template('notice_detail.html', family=family, notice=notice, can_send=can_send, mailto=mailto,
                           flash_key=DONE_MESSAGES.get(request.args.get('done', '')),
                           reasons=[], day=format_date)


@bp.post('/families/<uuid:identity>/notices/<uuid:notice_id>/sent')
def mark_notice_sent(identity, notice_id):
    store = notice_store()
    family = load_family(store, identity)
    notice = store.notice(identity, notice_id)
    if notice is None:
        abort(404)
    require_roles(*ROLES_BY_KIND[notice['kind']])
    if notice['status'] == 'draft':
        # TC-7.2 / TC-7.3: check the family as it is now, and the template for the notice's language.
        reasons = blocking_reasons(family, notice['kind'], notice['language'])
        if reasons:
            return render_template('notice_detail.html', family=family, notice=notice, can_send=True, mailto=None,
                                   flash_key=None, reasons=messages(reasons), day=format_date), 409
    result = store.mark_sent(identity, notice_id, g.staff['id'])
    if result is None:
        abort(404)
    return redirect(url_for('center.notice_detail', identity=identity, notice_id=notice_id,
                            done='sent' if result == 'sent' else 'already'))
