"""TD-39 family dashboard: a signed-in family sees its own children and their classes.

Read-only (GET routes only). Who the family is comes only from TD-38's server-side
family session, never from the browser.

Contract with TD-38 (Ralph), see TD39_FOR_RALPH.md:
  - For a valid family session, a before_request hook sets
        g.family = {'family_id': UUID, 'center_id': UUID, 'parent_name': str}
    and leaves g.family unset (or None) otherwise.
  - TD-38 calls init_family_portal(app) and redirects to url_for('family_portal.dashboard')
    after a successful family sign-in.
  - Optional endpoints used when present: 'family_auth.login' and 'family_auth.logout'.
"""
from uuid import UUID
import psycopg
from flask import Blueprint, abort, current_app, g, redirect, render_template, url_for
from psycopg.rows import dict_row

bp = Blueprint('family_portal', __name__, url_prefix='/family')
DAY_KEYS = ('day.sunday', 'day.monday', 'day.tuesday', 'day.wednesday', 'day.thursday', 'day.friday', 'day.saturday')


class FamilyPortalStore:
    """Every query is bound to BOTH the family's center and the family itself."""
    def __init__(self, url, center_id, family_id):
        self.url = url
        self.center_id = UUID(str(center_id))
        self.family_id = UUID(str(family_id))

    def connect(self):
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

    def children(self):
        with self.connect() as conn:
            return conn.execute('''SELECT id,first_name,last_name FROM students
                WHERE center_id=%s AND family_id=%s AND archived_at IS NULL ORDER BY first_name,last_name,id''',
                (self.center_id, self.family_id)).fetchall()

    def enrollments(self, student_id=None, enrollment_id=None):
        query = '''SELECT e.id,e.student_id,c.name AS class_name,c.weekday,c.start_time,c.end_time
            FROM enrollments e
            JOIN students s ON s.center_id=e.center_id AND s.id=e.student_id
            JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id
            WHERE e.center_id=%s AND s.family_id=%s AND e.status='confirmed\''''
        params = [self.center_id, self.family_id]
        if student_id is not None:
            query += ' AND e.student_id=%s'
            params.append(student_id)
        if enrollment_id is not None:
            query += ' AND e.id=%s'
            params.append(enrollment_id)
        with self.connect() as conn:
            return conn.execute(query + ' ORDER BY c.weekday,c.start_time,c.name,e.id', params).fetchall()


def store():
    factory = current_app.config.get('FAMILY_PORTAL_STORE_FACTORY', FamilyPortalStore)
    return factory(current_app.config['DATABASE_URL'], g.family['center_id'], g.family['family_id'])


def endpoint_url(name):
    return url_for(name) if name in current_app.view_functions else None


@bp.before_request
def signed_in_family():
    if not getattr(g, 'family', None):
        login = endpoint_url('family_auth.login')
        if login:
            return redirect(login)
        abort(401)


@bp.after_request
def private_page(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@bp.errorhandler(404)
def not_found(_):
    # No details: another family's child or enrollment looks exactly like a missing one.
    return render_template('center_not_found.html'), 404


@bp.errorhandler(psycopg.Error)
def unavailable(_):
    return render_template('management_error.html',message='Your family information is temporarily unavailable. Please try again shortly.'), 503


def page(template, **values):
    return render_template(template, day_keys=DAY_KEYS, family=g.family,
                           logout_url=endpoint_url('family_auth.logout'), **values)


@bp.get('/')
def dashboard():
    data = store()
    children = data.children()
    classes = data.enrollments()
    for child in children:
        child['classes'] = [row for row in classes if row['student_id'] == child['id']]
    return page('family_dashboard.html', children=children)


@bp.get('/children/<uuid:student_id>')
def child(student_id):
    data = store()
    child_row = next((c for c in data.children() if c['id'] == student_id), None)
    if child_row is None:
        abort(404)
    child_row['classes'] = data.enrollments(student_id=student_id)
    return page('family_child.html', child=child_row)


@bp.get('/enrollments/<uuid:enrollment_id>')
def enrollment(enrollment_id):
    rows = store().enrollments(enrollment_id=enrollment_id)
    if not rows:
        abort(404)
    child_row = next((c for c in store().children() if c['id'] == rows[0]['student_id']), None)
    if child_row is None:
        abort(404)
    child_row['classes'] = rows
    return page('family_child.html', child=child_row)


def init_family_portal(app):
    if bp.name not in app.blueprints:
        app.register_blueprint(bp)


@bp.get('/billing')
def billing():
    """Website BFF read: account/family/center are resolved only from the session.

    Billing's existing staff API trusts the website's service signature. This
    private adapter uses that server credential only for this fixed family read;
    it never grants the parent a staff role or returns the credential to them.
    No browser-supplied family, center, endpoint or financial write is accepted.
    """
    from decimal import Decimal
    from .billing_client import billing_get, family_path, BillingUnavailable, BillingNotFound
    from flask import request
    if any(key in request.args for key in ('family_id','center_id','identity')):
        abort(400)
    try:
        page_number=max(1,int(request.args.get('page','1')))
    except ValueError:
        abort(400)
    actor=dict(id=g.family.get('id') or g.family['family_id'],center_id=g.family['center_id'],access_role='billing_staff')
    try:
        data=billing_get(actor,family_path(g.family['family_id'],'statement'),{'from':'0001-01-01','to':'9999-12-31'})
        if str(data.get('family_id'))!=str(g.family['family_id']):
            raise ValueError('Unexpected family response')
        rows=data['installments'];payments=data['allocations'];totals={}
        for row in rows:
            currency=row['currency']
            if currency not in ('USD','LBP'):raise ValueError('Unknown currency')
            for field in ('amount','allocated','remaining'):
                row[field]=Decimal(str(row[field]))
                if not row[field].is_finite() or row[field]<0:raise ValueError('Invalid amount')
            total=totals.setdefault(currency,dict(remaining=Decimal(0),overdue=Decimal(0),paid=Decimal(0)))
            total['remaining']+=row['remaining'];total['paid']+=row['allocated']
            if row['is_overdue']:total['overdue']+=row['remaining']
        for payment in payments:
            payment['amount']=Decimal(str(payment['amount']))
            if payment['currency'] not in ('USD','LBP') or not payment['amount'].is_finite() or payment['amount']<0:raise ValueError('Invalid payment')
        pages=max(1,(len(rows)+19)//20);page_number=min(page_number,pages)
        payment_page=max(1,int(request.args.get('payments_page','1')))
        payment_pages=max(1,(len(payments)+19)//20);payment_page=min(payment_page,payment_pages)
    except (BillingUnavailable,BillingNotFound,ValueError,KeyError,TypeError):
        return page('parent_billing.html',unavailable=True),503
    return page('parent_billing.html',unavailable=False,totals=totals,as_of=data['as_of'],
        installments=rows[(page_number-1)*20:page_number*20],payments=payments[(payment_page-1)*20:payment_page*20],
        page_number=page_number,pages=pages,payment_page=payment_page,payment_pages=payment_pages)
