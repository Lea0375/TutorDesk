"""TD-5 business routes: identity comes only from TD-4's server-resolved session."""
from uuid import UUID, uuid4
from flask import Blueprint,abort,current_app,g,jsonify,redirect,render_template,request,url_for
import psycopg
from .auth import check_csrf
from .center_store import CenterRepository,RESOURCES,FINANCIAL
from .enrollment_inputs import FormError,parse_form

from datetime import date,time
from decimal import Decimal
from flask.json.provider import DefaultJSONProvider


class ExactJSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(value):
        if isinstance(value,(date,time)):
            return value.isoformat()
        if isinstance(value,(Decimal,UUID)):
            return str(value)
        return DefaultJSONProvider.default(value)


bp=Blueprint('center',__name__)


def require_roles(*allowed):
    if g.staff['access_role'] not in allowed:abort(403)


@bp.before_request
def signed_in_center():
    if not g.staff:
        if request.path.startswith('/api/'):
            return jsonify(error='Authentication required.'),401
        return redirect(url_for('auth.login'))
    # This center is resolved by the server-side session lookup, never request data.
    factory=current_app.config.get('CENTER_REPOSITORY_FACTORY',CenterRepository)
    g.center_data=factory(current_app.config['DATABASE_URL'],g.staff['center_id'])
    payload=request.get_json(silent=True) if request.is_json else request.form
    if 'center_id' in request.args or (payload and 'center_id' in payload):
        abort(400,description='Center is selected by your sign-in session.')
    if request.method in ('POST','PATCH','PUT','DELETE'):
        # JSON callers use the same CSRF token obtained from their signed-in page.
        if request.is_json:
            from flask import session
            import hmac
            expected=session.get('csrf','')
            supplied=request.headers.get('X-CSRF-Token','')
            if not expected or not hmac.compare_digest(expected.encode(),supplied.encode()):abort(403)
        else:check_csrf()


@bp.after_request
def private_data(response):
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    return response


@bp.errorhandler(404)
def absent(_):
    if request.path.startswith('/api/'):
        return jsonify(error='Not found.'),404
    return render_template('center_not_found.html'),404


@bp.errorhandler(psycopg.Error)
def database_error(_):
    # No SQL/server/row details in errors, including foreign-key failures.
    if request.path.startswith('/api/'):
        return jsonify(error='Request could not be completed.'),503
    return render_template('management_error.html',message='This section is temporarily unavailable. Please try again shortly. No changes have been confirmed.'),503


def resource_allowed(resource):
    if resource not in RESOURCES:abort(404)
    if resource in FINANCIAL:require_roles('owner_manager','billing_staff')


@bp.get('/api/search')
def search():
    resource=request.args.get('resource','families')
    if resource not in ('families','students','classes'):abort(400)
    query=request.args.get('q','').strip()
    if not query or len(query)>200:abort(400)
    try:
        limit=int(request.args.get('limit','20'))
        if not 1<=limit<=100:raise ValueError
    except ValueError:abort(400)
    return jsonify(items=g.center_data.search_records(resource,query,limit))


@bp.get('/api/<resource>')
def records(resource):
    resource_allowed(resource)
    try:
        limit=int(request.args.get('limit','100'))
        if not 1<=limit<=100:raise ValueError
        after=UUID(request.args['after']) if request.args.get('after') else None
    except ValueError:abort(400)
    return jsonify(g.center_data.list_records(resource,after,limit))


@bp.get('/api/<resource>/<uuid:identity>')
def record(resource,identity):
    resource_allowed(resource)
    row=g.center_data.get_record(resource,identity)
    if row is None:abort(404)
    return jsonify(item=row)


@bp.patch('/api/<resource>/<uuid:identity>')
def edit_record(resource,identity):
    # Deliberately small write surface. Other feature writes must use the same
    # center-bound repository pattern when their owners implement them.
    require_roles('owner_manager')
    if resource not in ('families','students','classes'):abort(404)
    values=request.get_json(silent=True)
    if not isinstance(values,dict) or not values:abort(400)
    if g.center_data.get_record(resource,identity) is None:abort(404)
    allowed={'families':{'parent_name','phone','email','preferred_language'},
             'students':{'first_name','last_name'},'classes':{'max_enrollment'}}[resource]
    if not set(values)<=allowed:abort(422)
    for key,value in values.items():
        if key=='max_enrollment':
            if isinstance(value,bool) or not isinstance(value,int) or value<=0:abort(422)
        elif key=='preferred_language':
            if value not in ('en','fr','ar'):abort(422)
        elif key in ('parent_name','first_name','last_name'):
            if not isinstance(value,str) or not value.strip() or len(value)>200:abort(422)
            values[key]=value.strip()
        elif value is not None and (not isinstance(value,str) or len(value)>254):abort(422)
    try:
        row=g.center_data.update_record(resource,identity,values)
    except psycopg.errors.CheckViolation:
        return jsonify(error='Change rejected by the booking or data rules.'),422
    if row is None:abort(404)
    return jsonify(item=row)


@bp.get('/billing')
def billing():
    require_roles('owner_manager','billing_staff')
    from .overdue_routes import billing_service_on,balances_page
    if billing_service_on():return balances_page()   # money comes from the Billing service when it is configured
    return render_template('billing.html',families=g.center_data.billing())


@bp.get('/billing/families/<uuid:identity>')
def family_billing(identity):
    require_roles('owner_manager','billing_staff')
    from .overdue_routes import billing_service_on,balance_details_page
    if billing_service_on():return balance_details_page(identity,back='balances')
    details=g.center_data.family_billing(identity)
    if details is None:abort(404)
    return render_template('family_billing.html',**details)


@bp.get('/classes')
def classes():
    from datetime import datetime, timezone
    query = request.args.get('q', '').strip()[:200]
    try:
        page = max(1, int(request.args.get('page', '1')))
    except ValueError:
        abort(400)
    sessions = g.center_data.availability()
    groups = {}
    for item in sessions:
        if query.casefold() in item['class_name'].casefold():
            groups.setdefault(str(item.get('class_id', item['class_name'])), []).append(item)
    ordered = sorted(groups.values(), key=lambda rows: rows[0]['class_name'].casefold())
    pages = max(1, (len(ordered) + 5) // 6)
    page = min(page, pages)
    shown = [item for rows in ordered[(page-1)*6:page*6] for item in rows]
    return render_template('center_classes.html', sessions=shown, now=datetime.now(timezone.utc),
                           page=page, pages=pages, query=query)


@bp.get('/classes/live-places')
def live_places():
    # FR-3/NF-7: the Classes page polls this, so places update on every screen without a refresh.
    # Same center-bound query as the page itself; only ids, status and counts are returned.
    return jsonify(sessions=[dict(occurrence_id=str(item['occurrence_id']),status=str(item['status']),
                                  available_places=int(item['available_places']))
                             for item in g.center_data.availability()])


@bp.route('/enrollment',methods=['GET','POST'])
def enrollment():
    require_roles('owner_manager','attendance_staff')
    values={};error=None
    submission_id=uuid4()
    if request.method=='POST':
        values=request.form.to_dict()
        try:
            fields=parse_form(values)
            submission_id=fields['submission_id']
            identity=g.center_data.enroll(fields)
            if request.headers.get('X-TD17-Async')=='1':
                return jsonify(state='saved',url=url_for('center.enrollment_receipt',identity=identity))
            return redirect(url_for('center.enrollment_receipt',identity=identity))
        except (LookupError,psycopg.errors.NoDataFound):abort(404)
        except FormError as exc:error=str(exc)
        except psycopg.errors.CheckViolation as exc:
            # Full class, from TD-9's ordinary check or TD-10's last-seat race lock (TC-1.3):
            # tell staff plainly instead of the generic message.
            full=(getattr(exc.diag,'constraint_name',None)=='td10_capacity_limit'
                  or (exc.diag.message_primary or '').startswith('This class session is full'))
            if full:
                error='This class is full. Another enrollment took the last place. Choose another session.'
            else:error='Enrollment could not be saved. Check the details and available places.'
        except psycopg.IntegrityError:error='Enrollment could not be saved. Check the linked details.'
    if error and request.headers.get('X-TD17-Async')=='1':
        return jsonify(state='rejected',error=error),422
    return render_template('center_enrollment.html',submission_id=values.get('submission_id') or submission_id,sessions=g.center_data.availability(),values=values,error=error),422 if error else 200


@bp.get('/enrollments/<uuid:identity>')
def enrollment_receipt(identity):
    require_roles('owner_manager','attendance_staff')
    row=g.center_data.enrollment_receipt(identity)
    if row is None:abort(404)
    return render_template('center_enrollment_receipt.html',item=row)


def init_center_routes(app):
    from decimal import Decimal
    from zoneinfo import ZoneInfo
    app.jinja_env.filters['money']=lambda amount,currency: format(Decimal(str(amount)),'.2f' if currency=='USD' else '.0f')
    app.jinja_env.filters['center_time']=lambda value,timezone: value.astimezone(ZoneInfo(timezone)).strftime('%d %b %Y %H:%M')
    app.jinja_env.globals['day_names']=('Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday')
    app.json=ExactJSONProvider(app)
    app.register_blueprint(bp)


@bp.get('/classes/<uuid:identity>/sessions')
def class_sessions(identity):
    from datetime import datetime, timezone
    rows = [item for item in g.center_data.availability() if str(item.get('class_id')) == str(identity)]
    if not rows:
        abort(404)
    upcoming = request.args.get('period', 'upcoming') != 'all'
    name = rows[0]['class_name']
    if upcoming:
        rows = [item for item in rows if item['starts_at'] >= datetime.now(timezone.utc)]
    rows.sort(key=lambda item: item['starts_at'])
    try:
        page = max(1, int(request.args.get('page', '1')))
    except ValueError:
        abort(400)
    pages = max(1, (len(rows)+11)//12)
    page = min(page, pages)
    return render_template('class_sessions.html', item=dict(id=identity,name=name),
        rows=rows[(page-1)*12:page*12],total=len(rows),page=page,pages=pages,upcoming=upcoming)
