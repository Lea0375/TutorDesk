"""TD-4 staff sign-in and owner administration. No public account registration."""
from functools import wraps
import hmac
import re
import secrets
from uuid import UUID
import click
from flask.cli import with_appcontext
from flask import Blueprint, abort, current_app, g, redirect, render_template, request, session, url_for
import psycopg
from werkzeug.security import check_password_hash, generate_password_hash
from .auth_store import ROLES

bp = Blueprint('auth', __name__)
FAILURE = 'Sign-in failed. Check your credentials and try again.'
# Unknown users also perform a real password-hash check; no quick existence failure.
DUMMY_HASH = generate_password_hash('not-a-real-account-'+secrets.token_urlsafe(24))
USERNAME = re.compile(r'^[a-z0-9][a-z0-9._@+\-]{2,127}$')


def repo():
    return current_app.extensions['staff_repository']


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def check_csrf():
    expected = session.get('csrf','')
    supplied = request.form.get('csrf','')
    if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
        abort(403)


def load_staff():
    g.staff = None
    token = session.get('auth_token')
    if isinstance(token,str) and len(token) <= 128:
        try:
            g.staff = repo().resolve(token)
            g.principal = g.staff
            if g.staff and session.get('active_staff_id'):
                from .accounts import accounts
                try:
                    g.staff = accounts().context(g.staff, session['active_staff_id'])
                except PermissionError:
                    session.pop('active_staff_id', None)
                    g.staff = g.principal
        except psycopg.Error:
            abort(503)
        if g.staff is None:
            session.clear()


def login_required(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        if g.staff is None:
            if getattr(g,'family',None):
                abort(403)
            return redirect(url_for('auth.login'))
        return fn(*args,**kwargs)
    return wrapped


def owner_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args,**kwargs):
        if g.staff['access_role'] != 'owner_manager':
            abort(403)
        return fn(*args,**kwargs)
    return wrapped


@bp.before_request
def configured():
    if not current_app.secret_key:
        abort(503, description='Staff sign-in is not configured.')


@bp.after_request
def private_response(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    return response


@bp.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'GET':
        if g.staff:
            return redirect(url_for('auth.workspace'))
        return render_template('login.html', error=None)
    check_csrf()
    username = request.form.get('username','').strip().lower()
    password = request.form.get('password','')
    try:
        if session.get('family_token'):
            from .family_auth import repository
            repository().revoke(session['family_token'])
        old = session.get('auth_token')
        if old:
            repo().revoke(old)
        session.clear()
        if callable(getattr(type(repo()), 'authenticate', None)):
            token=repo().authenticate(username,password)
            if not token:
                return render_template('login.html',error=FAILURE),401
            session['auth_token']=token
            session.permanent=True
            return redirect(url_for('auth.workspace'))
        user = repo().credential(username) if USERNAME.fullmatch(username) else None
        digest = user['password_hash'] if user else DUMMY_HASH
        candidate = password if len(password) <= 256 else ''
        try:
            matched = check_password_hash(digest, candidate)
        except (ValueError, TypeError):
            check_password_hash(DUMMY_HASH, candidate)
            matched = False
        eligible = user and user['is_active'] and user['access_role'] in ROLES
        if not matched or not eligible:
            return render_template('login.html', error=FAILURE), 401
        token = secrets.token_urlsafe(32)
        if not repo().start_session(user,token):
            return render_template('login.html', error=FAILURE), 401
        session['auth_token'] = token
        session.permanent = True
        return redirect(url_for('auth.workspace'))
    except psycopg.Error:
        abort(503)


@bp.post('/logout')
@login_required
def logout():
    check_csrf()
    try:
        repo().revoke(session['auth_token'])
    except psycopg.Error:
        abort(503)
    session.clear()
    return redirect(url_for('auth.login'))


@bp.get('/workspace')
@login_required
def workspace():
    return render_template('workspace.html')


def staff_page(error=None, code=200):
    return render_template('staff.html', people=repo().list_staff(g.staff['center_id']), error=error), code


@bp.route('/staff', methods=['GET','POST'])
@owner_required
def staff():
    try:
        if request.method == 'GET':
            return staff_page()
        check_csrf()
        # Center is derived from the authenticated administrator. A forged
        # center field cannot move an account to a different center.
        if request.form.get('center_id') != str(g.staff['center_id']):
            abort(403)
        role = request.form.get('access_role')
        if role not in ROLES:
            return staff_page('Choose a valid role.',422)
        if request.form.get('action') == 'assign':
            try:
                target = UUID(request.form.get('staff_id',''))
            except ValueError:
                return staff_page('Choose a staff member in your center.',422)
            repo().assign_role(g.staff,target,role)
            if str(target) == str(g.staff['id']) and role != 'owner_manager':
                session.clear()
                return redirect(url_for('auth.login'))
        elif request.form.get('action') == 'create':
            full_name = request.form.get('full_name','').strip()
            email = request.form.get('email','').strip()
            username = request.form.get('username','').strip().lower()
            password = request.form.get('password','')
            if not full_name or not email or len(full_name)>200 or len(email)>254:
                return staff_page('Staff name and email are required (maximum 200/254 characters).',422)
            if not USERNAME.fullmatch(username):
                return staff_page('Username must be 3–128 characters: letters, numbers, . _ @ + or -.',422)
            if not 12 <= len(password) <= 256:
                return staff_page('Initial password must be 12–256 characters.',422)
            repo().create_staff(g.staff,dict(full_name=full_name,email=email,username=username,
                password_hash=generate_password_hash(password),access_role=role))
        else:
            abort(400)
        return redirect(url_for('auth.staff'))
    except PermissionError:
        abort(403)
    except LookupError:
        abort(404)
    except ValueError as exc:
        return staff_page(str(exc),422)
    except psycopg.IntegrityError:
        return staff_page('Staff account could not be saved. Check the details or choose another username/email.',422)
    except psycopg.Error:
        abort(503)


@click.command('create-owner')
@click.option('--name',prompt='Owner full name')
@click.option('--email',prompt='Owner email')
@click.option('--username',prompt='Unique sign-in username')
@click.option('--center-id',default=None,help='Existing center UUID. Omit to create a center.')
@click.option('--center-name',default=None,help='Required when creating a new center.')
@click.password_option(confirmation_prompt=True)
@with_appcontext
def create_owner(name,email,username,center_id,center_name,password):
    """Trusted operator: create the first administrator, without a default password."""
    username=username.strip().lower()
    if not name.strip() or not email.strip() or not USERNAME.fullmatch(username):
        raise click.ClickException('Enter a name, email and valid unique username.')
    if not 12 <= len(password) <= 256:
        raise click.ClickException('Password must be 12–256 characters.')
    if not center_id and not center_name:
        raise click.ClickException('Supply --center-id or --center-name.')
    try:
        center_id=UUID(center_id) if center_id else None
        _,center=repo().bootstrap_owner(name.strip(),email.strip(),username,generate_password_hash(password),
                                     center_id=center_id,center_name=center_name)
    except (psycopg.Error,ValueError):
        raise click.ClickException('Owner creation failed. Check the database, center and unique account details.') from None
    click.echo('Owner created. Center ID: '+str(center))


def init_auth(app):
    app.before_request(load_staff)
    app.register_blueprint(bp)
    app.cli.add_command(create_owner)
    app.jinja_env.globals.update(csrf_token=csrf_token, role_labels=ROLES)
