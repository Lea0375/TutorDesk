"""Identity owns password verification, roles, accounts and revocable sessions."""
from functools import wraps
import os
import re
import secrets
from uuid import UUID

from flask import Flask, request
import jwt
import psycopg
from psycopg.rows import dict_row
from werkzeug.security import check_password_hash, generate_password_hash

from .database import connect
from .domain.auth_store import StaffRepository, ROLES
from .domain.family_auth import FamilyAuthRepository
from .domain.account_store import AccountStore
from .wire import pack, unpack

USERNAME=re.compile(r'^[a-z0-9][a-z0-9._@+\-]{2,127}$')
DUMMY=generate_password_hash(secrets.token_urlsafe(32))


def create_app(database_url=None,jwt_secret=None):
    app=Flask(__name__)
    app.config.update(DATABASE_URL=database_url or os.environ['DATABASE_URL'],
                      JWT_SECRET=jwt_secret or os.environ['TUTORDESK_JWT_SECRET'],MAX_CONTENT_LENGTH=32768)
    if len(app.config['JWT_SECRET'])<32:
        raise RuntimeError('Configure a private JWT secret of at least 32 characters')
    staff=StaffRepository(app.config['DATABASE_URL'])
    family=FamilyAuthRepository(app.config['DATABASE_URL'])

    def website(fn):
        @wraps(fn)
        def wrapped(*args,**kwargs):
            header=request.headers.get('Authorization','')
            try:
                if not header.startswith('Bearer '):raise ValueError
                claims=jwt.decode(header[7:],app.config['JWT_SECRET'],algorithms=['HS256'],
                                  audience='identity',issuer='tutordesk-web',
                                  options={'require':['exp','sub','aud','iss']})
                if claims['sub']!='website':raise ValueError
            except (jwt.PyJWTError,ValueError,TypeError):
                return {'error':'sign-in required'},401
            return fn(*args,**kwargs)
        return wrapped

    @app.after_request
    def private(response):
        response.headers['Cache-Control']='no-store'
        return response

    @app.errorhandler(psycopg.Error)
    def unavailable(_):
        return {'code':'unavailable'},503

    @app.get('/health/ready')
    def ready():
        try:
            with connect(app.config['DATABASE_URL'],connect_timeout=3) as conn:
                conn.execute('SELECT id FROM staff_sessions LIMIT 0')
            return {'status':'ready'}
        except psycopg.Error:
            return {'status':'unavailable'},503

    @app.post('/v1/<kind>/login')
    @website
    def login(kind):
        if kind not in ('staff','family'):return {'code':'not_found'},404
        body=request.get_json(silent=True) or {}
        username=body.get('username','');password=body.get('password','')
        if not isinstance(username,str) or not isinstance(password,str):return {'code':'invalid'},422
        repo=staff if kind=='staff' else family
        username=username.strip().lower()
        user=repo.credential(username) if USERNAME.fullmatch(username) else None
        candidate=password if len(password)<=256 else ''
        try:
            valid=check_password_hash(user['password_hash'] if user else DUMMY,candidate)
        except (ValueError,TypeError):
            check_password_hash(DUMMY,candidate);valid=False
        if not valid or not user or not user['is_active'] or (kind=='staff' and user['access_role'] not in ROLES):
            return {'result':None},200
        token=secrets.token_urlsafe(32)
        if not repo.start_session(user,token):return {'result':None},200
        return {'result':token},200

    @app.post('/v1/<kind>/<operation>')
    @website
    def sessions(kind,operation):
        if kind not in ('staff','family') or operation not in ('resolve','revoke'):
            return {'code':'not_found'},404
        body=request.get_json(silent=True) or {};token=body.get('token')
        if not isinstance(token,str) or not 1<=len(token)<=128:return {'code':'invalid'},422
        repo=staff if kind=='staff' else family
        result=getattr(repo,operation)(token)
        # No password hash or login credential ever leaves Identity.
        return {'result':pack(result)}

    @app.post('/v1/owner/<operation>')
    @website
    def owner(operation):
        body=request.get_json(silent=True) or {}
        try:
            actor=AccountStore(app.config['DATABASE_URL']).context(staff.resolve(body.get('session','')),body.get('active_staff_id'))
        except PermissionError:return {'code':'forbidden'},403
        if not actor:return {'code':'forbidden'},403
        if actor['access_role']!='owner_manager':return {'code':'forbidden'},403
        try:
            args=unpack(body.get('args',[]));kwargs=unpack(body.get('kwargs',{}))
            if operation=='list_staff':
                result=staff.list_staff(actor['center_id'])
            elif operation=='create_staff':
                details=args[0]
                if details['access_role'] not in ROLES or not USERNAME.fullmatch(details['username']):raise ValueError
                if not details['full_name'].strip() or len(details['full_name'])>200 or not details['email'] or len(details['email'])>254:raise ValueError
                if not details['password_hash'].startswith('scrypt:'):raise ValueError
                result=staff.create_staff(actor,details)
            elif operation=='assign_role':
                target,role=args
                if role not in ROLES:raise ValueError
                result=staff.assign_role(actor,UUID(str(target)),role)
            elif operation=='provision_family':
                identity,login_name,password_hash=args
                if not USERNAME.fullmatch(login_name) or not password_hash.startswith('scrypt:'):raise ValueError
                # Fetch the actual center-bound family from Academic; never trust browser ids or names.
                from .academic import family_profile
                record=family_profile(actor,UUID(str(identity)),app.config['JWT_SECRET'])
                if not record:raise LookupError
                with connect(app.config['DATABASE_URL'],row_factory=dict_row) as conn:
                    conn.execute('''INSERT INTO family_directory(id,center_id,parent_name) VALUES(%s,%s,%s)
                        ON CONFLICT(id) DO UPDATE SET parent_name=excluded.parent_name
                        WHERE family_directory.center_id=excluded.center_id''',
                        (identity,actor['center_id'],record['family']['parent_name']))
                result=family.provision(actor,identity,login_name,password_hash)
            else:
                return {'code':'not_found'},404
            return {'result':pack(result)}
        except PermissionError:return {'code':'forbidden'},403
        except LookupError:return {'code':'not_found'},404
        except ValueError as exc:return {'code':'validation','message':str(exc)[:300]},422
        except (TypeError,KeyError,IndexError):return {'code':'invalid'},422
        except psycopg.IntegrityError:return {'code':'integrity'},422


    @app.post('/v1/accounts/<operation>')
    @website
    def account_operations(operation):
        body=request.get_json(silent=True) or {}
        args=unpack(body.get('args',[]))
        data=AccountStore(app.config['DATABASE_URL'])
        try:
            if operation=='redeem':
                result=data.redeem(*args)
            else:
                kind=body.get('kind','staff')
                if kind not in ('staff','family'):raise ValueError
                principal=(staff if kind=='staff' else family).resolve(body.get('session',''))
                if not principal:raise PermissionError
                if operation=='change_password':
                    result=data.change_password(kind,principal,*args)
                elif kind!='staff':raise PermissionError
                elif operation=='context':result=data.context(principal,*args)
                elif operation=='centers':result=data.centers(principal)
                elif operation=='create_center':result=data.create_center(principal,*args)
                elif operation in ('issue_setup','save_staff','family_access','login_name'):
                    actor=data.context(principal,body.get('active_staff_id'))
                    if actor['access_role']!='owner_manager':raise PermissionError
                    if operation=='issue_setup' and args[0]=='family':
                        from .academic import family_profile
                        record=family_profile(actor,UUID(str(args[1])),app.config['JWT_SECRET'])
                        if not record:raise LookupError
                        with connect(app.config['DATABASE_URL']) as conn:
                            conn.execute('INSERT INTO family_directory(id,center_id,parent_name) VALUES(%s,%s,%s) ON CONFLICT(id) DO UPDATE SET parent_name=excluded.parent_name WHERE family_directory.center_id=excluded.center_id',(args[1],actor['center_id'],record['family']['parent_name']))
                    if operation=='issue_setup':result=data.issue_setup(actor,args[0],*args[1:])
                    elif operation=='login_name':result=data.login_name(args[0],actor,*args[1:])
                    else:result=getattr(data,operation)(actor,*args)
                else:return {'code':'not_found'},404
            return {'result':pack(result)}
        except PermissionError:return {'code':'forbidden'},403
        except LookupError:return {'code':'not_found'},404
        except ValueError as exc:return {'code':'validation','message':str(exc)[:300]},422
        except (TypeError,KeyError,IndexError):return {'code':'invalid'},422
        except psycopg.IntegrityError:return {'code':'integrity'},422

    return app
