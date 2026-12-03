"""Management screens share the center blueprint's permission and CSRF guards."""
from flask import abort,current_app,flash,g,jsonify,redirect,render_template,request,url_for
import psycopg
from .center_routes import bp,require_roles
from .management_store import ManagementStore

def store():
    factory=current_app.config.get('MANAGEMENT_STORE_FACTORY',ManagementStore)
    return factory(current_app.config['DATABASE_URL'],g.staff['center_id'])

@bp.get('/manage/<kind>')
def manage_records(kind):
    require_roles('owner_manager')
    if kind not in ('classes','families','students'):abort(404)
    archived=request.args.get('view')=='archived'
    try:page=max(1,int(request.args.get('page','1')))
    except ValueError:abort(400)
    query=request.args.get('q','').strip()[:200]
    rows=store().records(kind,archived,query,page)
    return render_template('manage_records.html',kind=kind,rows=rows[:20],archived=archived,page=page,has_next=len(rows)>20,query=query)

@bp.route('/manage/<kind>/<uuid:identity>/<action>',methods=['GET','POST'])
def lifecycle(kind,identity,action):
    require_roles('owner_manager')
    if kind not in ('classes','families','students') or action not in ('archive','restore','delete'):abort(404)
    row=store().record(kind,identity)
    if not row:abort(404)
    error=None
    if request.method=='POST':
        if request.form.get('confirm')!='yes':abort(400)
        try:
            store().lifecycle(kind,identity,action)
            if kind=='families' and action=='archive':
                from .accounts import accounts
                accounts().family_access(g.staff,identity,False)
            flash('Record deleted.' if action=='delete' else 'Record restored.' if action=='restore' else 'Record archived. Linked history was retained.')
            return redirect(url_for('center.manage_records',kind=kind,view='archived' if action=='archive' else 'active'))
        except ValueError as exc:error=str(exc)
        except psycopg.IntegrityError:error='This record has linked accounts or history and cannot be deleted. Archive it instead.'
        except psycopg.Error:error='The change could not be completed. If archiving a family, retry to confirm its account was disabled.'
    return render_template('lifecycle_confirm.html',kind=kind,item=row,action=action,error=error),422 if error else 200

@bp.route('/manage/classes/<uuid:identity>/edit',methods=['GET','POST'])
def edit_class(identity):
    require_roles('owner_manager')
    item=store().record('classes',identity)
    if not item:abort(404)
    error=None
    values={key:('' if value is None else str(value)) for key,value in item.items()}
    if request.method=='POST':
        values.update(request.form.to_dict())
        try:
            store().save_class(identity,values)
            flash('Class details saved.')
            return redirect(url_for('center.class_detail',identity=identity))
        except ValueError as exc:error=str(exc)
        except psycopg.IntegrityError:error='The change conflicts with capacity or linked lesson history. Existing details were retained.'
    return render_template('manage_class_edit.html',item=item,values=values,error=error),422 if error else 200

@bp.route('/manage/students/<uuid:identity>/edit',methods=['GET','POST'])
def edit_student(identity):
    require_roles('owner_manager')
    item=store().record('students',identity)
    if not item:abort(404)
    error=None
    if request.method=='POST':
        try:
            store().save_student(identity,request.form.to_dict())
            flash('Student details saved.')
            return redirect(url_for('center.family_profile',identity=item['family_id']))
        except ValueError as exc:error=str(exc)
    return render_template('manage_student.html',item=item,enrollments=store().enrollments(identity),makeups=store().makeups(identity),error=error),422 if error else 200

@bp.post('/manage/enrollments/<uuid:identity>/status')
def enrollment_status(identity):
    require_roles('owner_manager')
    try:
        store().set_enrollment(identity,request.form.get('status',''))
        flash('Enrollment status updated. Billing records were retained.')
    except (ValueError,psycopg.IntegrityError):
        flash('Enrollment change rejected. Check capacity, archived records and linked bookings.')
    return redirect(url_for('center.manage_records',kind='students'))


@bp.post('/manage/makeups/<uuid:identity>/cancel')
def cancel_makeup(identity):
    require_roles('owner_manager')
    store().cancel_makeup(identity)
    flash('Makeup booking cancelled. Its history was retained and its place released.')
    return redirect(url_for('center.manage_records',kind='students'))

@bp.route('/manage/families/new',methods=['GET','POST'])
def create_family():
    require_roles('owner_manager')
    from uuid import uuid4,UUID
    from .i18n import translate
    values=request.form.to_dict() if request.method=='POST' else {}
    identity=values.get('submission_id') or str(uuid4())
    error=None
    if request.method=='POST':
        try:
            identity=UUID(values.get('submission_id',''))
            store().create_family(identity,values)
            flash('Family added. You can now add children and set up parent access.')
            return redirect(url_for('center.family_profile',identity=identity))
        except ValueError as exc:error=translate(str(exc)) if str(exc).startswith('error.') else str(exc)
        except psycopg.IntegrityError:error='The family could not be added. Check the details and try again.'
    return render_template('record_create.html',kind='family',values=values,submission_id=identity,error=error),422 if error else 200

@bp.route('/manage/families/<uuid:identity>/students/new',methods=['GET','POST'])
def create_student(identity):
    require_roles('owner_manager')
    from uuid import uuid4,UUID
    family=store().record('families',identity)
    if not family:abort(404)
    values=request.form.to_dict() if request.method=='POST' else {}
    submission=values.get('submission_id') or str(uuid4())
    error=None
    if request.method=='POST':
        try:
            submission=UUID(values.get('submission_id',''))
            store().create_student(identity,submission,values)
            flash('Child added. Use Enrollment when they are ready to join a class.')
            return redirect(url_for('center.family_profile',identity=identity))
        except ValueError as exc:error=str(exc)
        except psycopg.IntegrityError:error='The child could not be added. Check the family and try again.'
    return render_template('record_create.html',kind='student',family=family,values=values,submission_id=submission,error=error),422 if error else 200

@bp.route('/manage/students/<uuid:identity>/enroll',methods=['GET','POST'])
def enroll_existing(identity):
    require_roles('owner_manager')
    from uuid import uuid4
    from .enrollment_inputs import FormError
    item=store().record('students',identity)
    if not item:abort(404)
    family=store().record('families',item['family_id'])
    if not family:abort(404)
    values=request.form.to_dict() if request.method=='POST' else {'language':family.get('preferred_language') or ''}
    submission=values.get('submission_id') or str(uuid4())
    error=None
    if request.method=='POST':
        try:
            enrollment=store().enroll_existing(identity,values)
            if request.headers.get('X-TD17-Async')=='1':
                return jsonify(state='saved',url=url_for('center.enrollment_receipt',identity=enrollment))
            return redirect(url_for('center.enrollment_receipt',identity=enrollment))
        except (ValueError,FormError) as exc:error=str(exc)
        except psycopg.IntegrityError:error='Enrollment was not confirmed. Check available places, existing enrollment and archived records.'
    if error and request.headers.get('X-TD17-Async')=='1':
        return jsonify(state='rejected',error=error),422
    from datetime import datetime,timezone
    upcoming=[lesson for lesson in g.center_data.availability() if lesson['starts_at']>=datetime.now(timezone.utc)]
    return render_template('existing_enrollment.html',item=item,family=family,values=values,submission_id=submission,
        sessions=upcoming,error=error),422 if error else 200
