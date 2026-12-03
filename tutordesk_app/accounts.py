"""Account routes use the same identity owner in legacy and service deployments."""
import secrets
from uuid import UUID
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
import psycopg
from werkzeug.security import generate_password_hash
from .account_store import AccountStore
from .auth import check_csrf, owner_required, repo
from .service_client import configured, call

bp=Blueprint('accounts',__name__)

class RemoteAccounts:
    def invoke(self,name,*args,kind='staff'):
        return call('IDENTITY','/v1/accounts/'+name,dict(args=args,kind=kind,session=session.get('family_token' if kind=='family' else 'auth_token',''),active_staff_id=session.get('active_staff_id')))
    def context(self,principal,target=None):return self.invoke('context',target)
    def centers(self,principal):return self.invoke('centers')
    def create_center(self,principal,name):return self.invoke('create_center',name)
    def issue_setup(self,actor,kind,identity,username):return self.invoke('issue_setup',kind,identity,username)
    def redeem(self,token,password):return self.invoke('redeem',token,password)
    def change_password(self,kind,actor,old,new):return self.invoke('change_password',old,new,kind=kind)
    def save_staff(self,actor,identity,values):return self.invoke('save_staff',identity,values)
    def family_access(self,actor,identity,active):return self.invoke('family_access',identity,active)
    def login_name(self,kind,actor,identity):return self.invoke('login_name',kind,identity)

def accounts():
    override=current_app.config.get('ACCOUNT_STORE')
    return override or (RemoteAccounts() if configured('IDENTITY') else AccountStore(current_app.config['DATABASE_URL']))

@bp.after_request
def private(response):
    response.headers['Cache-Control']='no-store'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    return response

@bp.errorhandler(psycopg.Error)
def unavailable(_):
    return render_template('management_error.html',message='The change could not be saved. Check linked records or try again shortly.'),503

@bp.route('/account/centers',methods=['GET','POST'])
@owner_required
def centers():
    principal=getattr(g,'principal',None) or g.staff
    error=None
    if request.method=='POST':
        check_csrf()
        try:
            if request.form.get('action')=='create':
                target=accounts().create_center(principal,request.form.get('name',''))

            else:
                target=UUID(request.form.get('staff_id',''))
            context=accounts().context(principal,target) # verify grant before changing the session
            if configured('ACADEMIC'):
                call('ACADEMIC','/v1/management/ensure_center',{'args':[context['center_name']],'kwargs':{}},actor=context)
            session['active_staff_id']=str(target)
            # Never carry TD-17 per-person recovery state into the other center.
            return redirect(url_for('auth.workspace'))
        except ValueError as exc:error=str(exc)
    return render_template('owner_centers.html',memberships=accounts().centers(principal),principal=principal,error=error),422 if error else 200

@bp.route('/account/password',methods=['GET','POST'])
def password():
    if not g.staff and not getattr(g,'family',None):return redirect(url_for('auth.login'))
    error=None
    if request.method=='POST':
        check_csrf()
        try:
            if request.form.get('password')!=request.form.get('confirm'):raise ValueError('The new passwords do not match.')
            kind='staff' if g.staff else 'family'
            actor=(getattr(g,'principal',None) or g.staff) if g.staff else g.family
            accounts().change_password(kind,actor,request.form.get('current_password',''),request.form.get('password',''))
            session.clear()
            flash('Password changed. Sign in again with your new password.')
            return redirect(url_for('auth.login' if kind=='staff' else 'family_auth.login'))
        except ValueError as exc:error=str(exc)
    return render_template('account_password.html',error=error),422 if error else 200

@bp.route('/account/setup',methods=['GET','POST'])
def setup():
    # Keep the bearer invitation out of the address bar after the first GET.
    # Signed cookie contents are visible to their holder; the value is already
    # that holder's one-time invitation and is never a manager session credential.
    if request.method=='GET' and request.args.get('token'):
        token=request.args['token']
        if not 20<=len(token)<=128:abort(400)
        session['setup_token']=token
        return redirect(url_for('accounts.setup'))
    error=None
    if request.method=='POST':
        check_csrf()
        try:
            if request.form.get('password')!=request.form.get('confirm'):raise ValueError('The passwords do not match.')
            kind=accounts().redeem(session.get('setup_token',''),request.form.get('password',''))
            session.clear()
            flash('Your password is set. You can now sign in.')
            return redirect(url_for('auth.login' if kind=='staff' else 'family_auth.login'))
        except ValueError as exc:error=str(exc)
    return render_template('account_setup.html',error=error),422 if error else 200

@bp.route('/accounts/<kind>/<uuid:identity>/setup',methods=['GET','POST'])
@owner_required
def invite(kind,identity):
    if kind not in ('staff','family'):abort(404)
    if kind=='family':
        from .family_routes import store
        details=store().family_profile(identity)
        if not details:abort(404)
        from .management_routes import store as management
        family_record=management().record('families',identity)
        if family_record and family_record.get('archived_at'):abort(409,description='Restore the family before issuing access.')
        label=details['family']['parent_name']
    else:
        people=repo().list_staff(g.staff['center_id'])
        person=next((p for p in people if str(p['id'])==str(identity)),None)
        if not person:abort(404)
        label=person['full_name']
    error=None;link=None
    username=accounts().login_name(kind,g.staff,identity)
    if request.method=='POST':
        check_csrf()
        try:
            token=accounts().issue_setup(g.staff,kind,identity,request.form.get('username',''))
            # Host comes from this trusted deployment's request. No supplied return URL.
            link=url_for('accounts.setup',token=token,_external=True)
        except ValueError as exc:error=str(exc)
    return render_template('account_invite.html',label=label,username=username,error=error,link=link),422 if error else 200

@bp.post('/accounts/family/<uuid:identity>/access')
@owner_required
def family_access(identity):
    check_csrf()
    from .family_routes import store
    if not store().family_profile(identity):abort(404)
    from .management_routes import store as management
    family_record=management().record('families',identity)
    if request.form.get('active')=='1' and family_record and family_record.get('archived_at'):abort(409,description='Restore the family first.')
    accounts().family_access(g.staff,identity,request.form.get('active')=='1')
    flash('Family account access updated.')
    return redirect(url_for('center.family_profile',identity=identity))

@bp.route('/accounts/staff/new',methods=['GET','POST'])
@owner_required
def create_staff():
    error=None;link=None
    if request.method=='POST':
        check_csrf()
        from .auth import USERNAME
        from .auth_store import ROLES
        name=request.form.get('full_name','').strip();email=request.form.get('email','').strip()
        username=request.form.get('username','').strip().lower();role=request.form.get('access_role','')
        try:
            if not name or not email or len(name)>200 or len(email)>254 or not USERNAME.fullmatch(username) or role not in ROLES:raise ValueError('Check the name, email, sign-in name and role.')
            identity=repo().create_staff(g.staff,dict(full_name=name,email=email,username=username,access_role=role,password_hash=generate_password_hash(secrets.token_urlsafe(32))))
            token=accounts().issue_setup(g.staff,'staff',identity,username)
            link=url_for('accounts.setup',token=token,_external=True)
        except ValueError as exc:error=str(exc)
        except psycopg.IntegrityError:error='That sign-in name or email is already in use.'
    return render_template('staff_create.html',error=error,link=link),422 if error else 200

@bp.route('/accounts/staff/<uuid:identity>/edit',methods=['GET','POST'])
@owner_required
def edit_staff(identity):
    person=next((p for p in repo().list_staff(g.staff['center_id']) if str(p['id'])==str(identity)),None)
    if not person:abort(404)
    error=None
    if request.method=='POST':
        check_csrf()
        try:
            accounts().save_staff(g.staff,identity,request.form.to_dict())
            flash('Staff details saved.')
            return redirect(url_for('auth.staff'))
        except ValueError as exc:error=str(exc)
    return render_template('staff_edit.html',person=person,error=error),422 if error else 200


@bp.get('/account/access')
@owner_required
def account_access():
    from uuid import uuid5,NAMESPACE_URL
    from .management_routes import store
    family_id=uuid5(NAMESPACE_URL,'tutordesk-live-demo-family/'+str(g.staff['center_id']))
    family=store().record('families',family_id)
    people=[p for p in repo().list_staff(g.staff['center_id']) if p.get('login_name') in ('attendance.staff','billing.staff','demo.attendance','demo.billing')]
    return render_template('account_access.html',people=people,family=family,family_login=accounts().login_name('family',g.staff,family_id) if family else '')
