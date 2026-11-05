"""TD-5 business routes: identity comes only from TD-4's server-resolved session."""
from uuid import UUID
from flask import Blueprint,abort,current_app,g,jsonify,redirect,render_template,request,url_for
import psycopg
from .auth import check_csrf
from .center_store import CenterRepository,RESOURCES,FINANCIAL
from .enrollment_inputs import FormError,parse_form

from datetime import date,datetime,time
from decimal import Decimal
from zoneinfo import ZoneInfo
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
    return render_template('error.html',code=503),503


def resource_allowed(resource):
    if resource not in RESOURCES:abort(404)
    if resource in FINANCIAL:require_roles('owner_manager','billing_staff')


def all_records(repository,resource):
    # Follows the same center-bound pagination as the API; capped so a page stays bounded.
    rows,after=[],None
    for _ in range(50):
        page=repository.list_records(resource,after,100)
        rows+=page['items']
        if not page['next_cursor']:break
        after=UUID(page['next_cursor'])
    return rows


def session_view(item):
    """Add the display facts staff read off a session; the booking rules stay in SQL."""
    zone=ZoneInfo(item['timezone'])
    local=item['starts_at'].astimezone(zone)
    center_today=datetime.now(zone).date()
    capacity=item.get('max_enrollment')
    booked=(item.get('confirmed_enrollments') or 0)+(item.get('confirmed_makeups') or 0)
    places=item['available_places']
    if item['status']!='scheduled':state=item['status']
    elif places<=0:state='full'
    elif places<=2:state='low'
    else:state='open'
    return dict(item,local=local,local_date=local.date(),booked=booked,capacity=capacity,state=state,
                is_today=local.date()==center_today,is_past=local.date()<center_today,
                fill=min(100,round(100*booked/capacity)) if capacity else 0)


def day_groups(sessions):
    groups=[]
    for item in sessions:
        if not groups or groups[-1]['date']!=item['local_date']:
            groups.append(dict(date=item['local_date'],sessions=[],is_today=item['is_today']))
        groups[-1]['sessions'].append(item)
    return groups


def workspace_summary(staff):
    """Dashboard figures from the same center-bound queries. None if the database is away."""
    factory=current_app.config.get('CENTER_REPOSITORY_FACTORY',CenterRepository)
    if factory is CenterRepository and not current_app.config['DATABASE_URL']:
        return None
    try:
        data=factory(current_app.config['DATABASE_URL'],staff['center_id'])
        sessions=[session_view(item) for item in data.availability()]
        today=[item for item in sessions if item['is_today']]
        upcoming=[item for item in sessions if not item['is_past'] and not item['is_today'] and item['status']=='scheduled']
        summary=dict(today=today,upcoming=upcoming[:4],
                     today_open=sum(item['available_places'] for item in today if item['status']=='scheduled'),
                     families=len(all_records(data,'families')),students=len(all_records(data,'students')),
                     billing=None)
        if staff['access_role'] in ('owner_manager','billing_staff'):
            rows=data.billing()
            overdue=[r for r in rows if r['usd_overdue']>0 or r['lbp_overdue']>0]
            summary['billing']=dict(
                usd_remaining=sum(r['usd_remaining'] for r in rows),lbp_remaining=sum(r['lbp_remaining'] for r in rows),
                usd_overdue=sum(r['usd_overdue'] for r in rows),lbp_overdue=sum(r['lbp_overdue'] for r in rows),
                overdue=overdue[:5],overdue_count=len(overdue))
        return summary
    except psycopg.Error:
        return None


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
    rows=g.center_data.billing()
    totals={key:sum(row[key] for row in rows) for key in ('usd_remaining','lbp_remaining','usd_overdue','lbp_overdue')}
    return render_template('billing.html',families=rows,totals=totals)


@bp.get('/billing/families/<uuid:identity>')
def family_billing(identity):
    require_roles('owner_manager','billing_staff')
    details=g.center_data.family_billing(identity)
    if details is None:abort(404)
    return render_template('family_billing.html',**details)


@bp.get('/classes')
def classes():
    sessions=[session_view(item) for item in g.center_data.availability()]
    return render_template('center_classes.html',
                           upcoming=day_groups([s for s in sessions if not s['is_past']]),
                           past=day_groups([s for s in sessions if s['is_past']][::-1]))


@bp.get('/families')
def families():
    classes={row['id']:row.get('name') for row in all_records(g.center_data,'classes')}
    taking={}
    for row in all_records(g.center_data,'enrollments'):
        if row.get('status')=='confirmed':
            taking.setdefault(row['student_id'],[]).append(classes.get(row['class_id']))
    children={}
    for row in all_records(g.center_data,'students'):
        children.setdefault(row.get('family_id'),[]).append(dict(row,classes=sorted(filter(None,taking.get(row['id'],[])))))
    rows=[dict(family,students=children.get(family['id'],[])) for family in all_records(g.center_data,'families')]
    rows.sort(key=lambda family:(family.get('parent_name') or '').casefold())
    return render_template('families.html',families=rows)


@bp.route('/enrollment',methods=['GET','POST'])
def enrollment():
    require_roles('owner_manager','attendance_staff')
    values={};error=None;error_field=None
    if request.method=='POST':
        values=request.form.to_dict()
        try:
            fields=parse_form(values)
            identity=g.center_data.enroll(fields)
            return redirect(url_for('center.enrollment_receipt',identity=identity))
        except LookupError:abort(404)
        except FormError as exc:error,error_field=str(exc),exc.field
        except psycopg.errors.CheckViolation:error='Enrollment could not be saved. Check the details and available places.'
        except psycopg.IntegrityError:error='Enrollment could not be saved. Check the linked details.'
    sessions=[session_view(item) for item in g.center_data.availability()]
    bookable=[item for item in sessions if item['status']=='scheduled' and not item['is_past']]
    return render_template('center_enrollment.html',sessions=bookable,values=values,error=error,error_field=error_field),422 if error else 200


@bp.get('/enrollments/<uuid:identity>')
def enrollment_receipt(identity):
    require_roles('owner_manager','attendance_staff')
    row=g.center_data.enrollment_receipt(identity)
    if row is None:abort(404)
    return render_template('center_enrollment_receipt.html',item=row)


def init_center_routes(app):
    app.jinja_env.filters['money']=lambda amount,currency: format(Decimal(str(amount)),'.2f' if currency=='USD' else '.0f')
    app.jinja_env.filters['money_group']=lambda amount,currency: format(Decimal(str(amount)),',.2f' if currency=='USD' else ',.0f')
    app.jinja_env.filters['nice_date']=lambda value: value.strftime('%d %b %Y').lstrip('0')
    app.jinja_env.filters['day_title']=lambda value: value.strftime('%A %d %B').replace(' 0',' ')
    app.jinja_env.filters['center_time']=lambda value,timezone: value.astimezone(ZoneInfo(timezone)).strftime('%d %b %Y %H:%M')
    app.jinja_env.globals['day_names']=('Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday')
    app.json=ExactJSONProvider(app)
    app.register_blueprint(bp)
