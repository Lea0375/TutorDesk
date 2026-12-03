"""TD-38: owner-provisioned, password-based family access; no email provider required."""
import secrets
from flask import Blueprint, abort, current_app, g, redirect, render_template, request, session, url_for
import psycopg
from psycopg.rows import dict_row
from werkzeug.security import check_password_hash, generate_password_hash
from .auth import DUMMY_HASH, USERNAME, check_csrf, owner_required, repo
from .auth_store import StaffRepository, token_digest
from .i18n import translate as t

bp = Blueprint('family_auth', __name__)


class FamilyAuthRepository:
    def __init__(self, url):
        self.url = url

    def connect(self):
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

    def credential(self, login_name):
        with self.connect() as conn:
            return conn.execute('SELECT * FROM family_accounts WHERE login_name=%s', (login_name,)).fetchone()

    def start_session(self, user, token):
        with self.connect() as conn:
            return conn.execute('''INSERT INTO family_sessions(center_id,account_id,token_hash,auth_version,expires_at)
                SELECT center_id,id,%s,auth_version,now()+interval '8 hours' FROM family_accounts
                WHERE id=%s AND center_id=%s AND is_active AND auth_version=%s RETURNING id''',
                (token_digest(token),user['id'],user['center_id'],user['auth_version'])).fetchone() is not None

    def resolve(self, token):
        with self.connect() as conn:
            return conn.execute('''SELECT a.id,a.center_id,a.family_id,a.auth_version,f.parent_name,c.name AS center_name
                FROM family_sessions s JOIN family_accounts a ON a.center_id=s.center_id AND a.id=s.account_id
                JOIN families f ON f.center_id=a.center_id AND f.id=a.family_id
                JOIN centers c ON c.id=a.center_id
                WHERE s.token_hash=%s AND s.expires_at>now() AND a.is_active AND a.auth_version=s.auth_version AND f.archived_at IS NULL''',
                (token_digest(token),)).fetchone()

    def revoke(self, token):
        with self.connect() as conn:
            conn.execute('DELETE FROM family_sessions WHERE token_hash=%s',(token_digest(token),))

    def family(self, center, identity):
        with self.connect() as conn:
            return conn.execute('SELECT id,parent_name FROM families WHERE center_id=%s AND id=%s',
                                (center,identity)).fetchone()

    def provision(self, actor, identity, login_name, password_hash):
        with self.connect() as conn:
            StaffRepository.authorize(conn, actor)
            family=conn.execute('SELECT id FROM families WHERE center_id=%s AND id=%s FOR UPDATE',
                                (actor['center_id'],identity)).fetchone()
            if family is None:
                raise LookupError
            conn.execute('''INSERT INTO family_accounts(center_id,family_id,login_name,password_hash)
                VALUES(%s,%s,%s,%s) ON CONFLICT(center_id,family_id) DO UPDATE
                SET login_name=excluded.login_name,password_hash=excluded.password_hash,is_active=TRUE''',
                (actor['center_id'],identity,login_name,password_hash))


def repository():
    return current_app.extensions['family_auth_repository']


def load_family():
    g.family=None
    token=session.get('family_token')
    if isinstance(token,str) and len(token)<=128:
        try:
            g.family=repository().resolve(token)
        except psycopg.Error:
            abort(503)
        if g.family is None:
            session.clear()


def clear_identity():
    if session.get('auth_token'):
        repo().revoke(session['auth_token'])
    if session.get('family_token'):
        repository().revoke(session['family_token'])
    session.clear()


@bp.before_request
def configured():
    if not current_app.secret_key:
        abort(503)


@bp.after_request
def private(response):
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    return response


@bp.route('/family/login',methods=['GET','POST'])
def login():
    error=None
    if request.method=='GET':
        if g.family:
            return redirect(url_for('family_portal.dashboard'))
    else:
        check_csrf()
        username=request.form.get('username','').strip().lower()
        password=request.form.get('password','')
        try:
            clear_identity()
            if callable(getattr(type(repository()), 'authenticate', None)):
                token=repository().authenticate(username,password)
                if token:
                    session['family_token']=token
                    session.permanent=True
                    return redirect(url_for('family_portal.dashboard'))
                return render_template('family_login.html',error=t('family_access.failure')),401
            user=repository().credential(username) if USERNAME.fullmatch(username) else None
            digest=user['password_hash'] if user else DUMMY_HASH
            candidate=password if len(password)<=256 else ''
            try:
                matched=check_password_hash(digest,candidate)
            except (ValueError,TypeError):
                check_password_hash(DUMMY_HASH,candidate)
                matched=False
            if user and user['is_active'] and matched:
                token=secrets.token_urlsafe(32)
                if repository().start_session(user,token):
                    session['family_token']=token
                    session.permanent=True
                    return redirect(url_for('family_portal.dashboard'))
            error=t('family_access.failure')
        except psycopg.Error:
            abort(503)
    return render_template('family_login.html',error=error),401 if error else 200


@bp.post('/family/logout')
def logout():
    if not g.family:
        abort(401)
    check_csrf()
    try:
        clear_identity()
    except psycopg.Error:
        abort(503)
    return redirect(url_for('family_auth.login'))


@bp.route('/families/<uuid:identity>/account',methods=['GET','POST'])
@owner_required
def provision(identity):
    error=None
    try:
        family=repository().family(g.staff['center_id'],identity)
        if family is None:
            abort(404)
        if request.method=='POST':
            check_csrf()
            # A client cannot select a center, family identity or role for the account.
            if set(request.form) - {'csrf','username','password'}:
                abort(400)
            username=request.form.get('username','').strip().lower()
            password=request.form.get('password','')
            if not USERNAME.fullmatch(username) or not 12<=len(password)<=256:
                error=t('family_access.validation')
            else:
                repository().provision(g.staff,identity,username,generate_password_hash(password))
                return redirect(url_for('center.family_profile',identity=identity))
        return render_template('family_account.html',family=family,error=error),422 if error else 200
    except PermissionError:
        abort(403)
    except LookupError:
        abort(404)
    except psycopg.IntegrityError:
        return render_template('family_account.html',family=family,error=t('family_access.save_failed')),422
    except psycopg.Error:
        abort(503)


def init_family_auth(app):
    app.extensions['family_auth_repository']=app.config.get('FAMILY_AUTH_REPOSITORY') or FamilyAuthRepository(app.config['DATABASE_URL'])
    app.before_request(load_family)
    app.register_blueprint(bp)
