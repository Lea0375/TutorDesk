"""Academic API. Booking rules and transactions execute only in this service."""
import inspect
import os
from uuid import UUID

from flask import Flask, g, request
import psycopg

from .auth import require_role
from .database import connect
from .wire import pack, unpack
from .domain.center_store import CenterRepository, FINANCIAL
from .domain.class_store import ClassStore, ClassFormError
from .domain.family_store import FamilyStore
from .domain.attendance_store import AttendanceStore, RosterError
from .domain.makeup_store import MakeupStore
from .domain.recovery_store import RecoveryStore
from .domain.family_portal import FamilyPortalStore
from .domain.plan_routes import PlanEnrollments
from .domain.overdue_routes import OverdueNames
from .domain.notice_store import NoticeStore
from .domain.statement_store import StatementStore
from .domain.directory import Directory
from .domain.management_store import ManagementStore

READ = ('owner', 'manager', 'attendance', 'billing')
TEACH = ('owner', 'manager', 'attendance')
MONEY = ('owner', 'manager', 'billing')
# No client-selected Python method, database connection, or SQL is ever dispatched.
OPERATIONS = {
 'management': (ManagementStore, {m: ('owner','manager') for m in ('enroll_existing','create_family','create_student','records','record','lifecycle','save_student','save_class','enrollments','set_enrollment','makeups','cancel_makeup','ensure_center')}),
 'center': (CenterRepository, {
     'availability': READ, 'list_records': READ, 'get_record': READ, 'search_records': READ,
     'update_record': ('owner','manager'), 'enroll': TEACH, 'enrollment_receipt': TEACH}),
 'classes': (ClassStore, {'list_classes': READ, 'get_class': READ, 'create_class': TEACH}),
 'families': (FamilyStore, {'families_overview': READ, 'family_profile': READ, 'save_family_profile': TEACH}),
 'attendance': (AttendanceStore, {'sessions': TEACH, 'lesson': TEACH, 'save': TEACH,
                                'history': TEACH, 'practice_roster': ('owner','manager')}),
 'makeups': (MakeupStore, {'absences': TEACH, 'details': TEACH, 'book': TEACH}),
 'recovery': (RecoveryStore, {'reconcile': TEACH}),
 'portal': (FamilyPortalStore, {'children': ('family',), 'enrollments': ('family',)}),
 'plans': (PlanEnrollments, {'enrollment': MONEY}),
 'names': (OverdueNames, {m: MONEY for m in ('families','all_families','enrollments','family','students')}),
 'notices': (NoticeStore, {'family': READ, 'upcoming_lessons': TEACH}),
 'statements': (StatementStore, {'center_today': MONEY}),
 'directory': (Directory, {'names': MONEY}),
}


def create_app(database_url=None, jwt_secret=None):
    app = Flask(__name__)
    app.config.update(DATABASE_URL=database_url or os.environ['DATABASE_URL'],
                      JWT_SECRET=jwt_secret or os.environ['TUTORDESK_JWT_SECRET'], MAX_CONTENT_LENGTH=65536)
    if len(app.config['JWT_SECRET']) < 32:
        raise RuntimeError('Configure a private JWT secret of at least 32 characters')

    @app.after_request
    def private(response):
        response.headers['Cache-Control']='no-store'
        return response

    @app.get('/health/ready')
    def ready():
        try:
            with connect(app.config['DATABASE_URL'], connect_timeout=3) as conn:
                conn.execute('SELECT id FROM classes LIMIT 0')
            return {'status':'ready'}
        except psycopg.Error:
            return {'status':'unavailable'},503

    @app.post('/v1/<resource>/<operation>')
    @require_role(*READ, 'family')
    def dispatch(resource, operation):
        if resource not in OPERATIONS or operation not in OPERATIONS[resource][1]:
            return {'error':'not found'},404
        cls, methods=OPERATIONS[resource]
        if g.role not in methods[operation]:
            return {'error':'forbidden'},403
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)-{'args','kwargs'}:
            return {'error':'invalid request'},422
        try:
            args=unpack(body.get('args',[]));kwargs=unpack(body.get('kwargs',{}))
            if not isinstance(args,list) or not isinstance(kwargs,dict):
                raise ValueError
            if resource=='portal':
                # family_id is signed by the website after Identity resolves its session.
                instance=cls(app.config['DATABASE_URL'],g.center_id,g.family_id)
            else:
                instance=cls(app.config['DATABASE_URL'],g.center_id)
            method=getattr(instance,operation)
            if operation=='practice_roster':
                args=[ClassStore(app.config['DATABASE_URL'],g.center_id)];kwargs={}
            bound=inspect.signature(method).bind(*args,**kwargs)
            if resource=='center' and bound.arguments.get('resource') in FINANCIAL:
                return {'error':'use Billing for money data'},404
            if resource=='center' and operation=='update_record':
                values=bound.arguments['values'];res=bound.arguments['resource']
                if res=='classes' and (set(values)!={'max_enrollment'} or type(values['max_enrollment']) is not int or values['max_enrollment']<=0):
                    raise ValueError
                if res=='families' and 'preferred_language' in values and values['preferred_language'] not in (None,'en','fr','ar'):
                    raise ValueError
                for key,value in values.items():
                    if key!='max_enrollment' and value is not None and (not isinstance(value,str) or len(value)>254):
                        raise ValueError
            if resource=='attendance' and operation=='save':
                bound.arguments['staff_id']=UUID(g.staff_id)
                bound.arguments['marks']={UUID(str(k)):v for k,v in bound.arguments['marks'].items()}
            result=method(*bound.args,**bound.kwargs)
            return {'result':pack(result)}
        except ClassFormError as exc:
            return {'code':'class_form','fields':exc.fields},422
        except RosterError as exc:
            return {'code':'roster','message':str(exc)},422
        except LookupError:
            return {'code':'not_found'},404
        except ValueError as exc:
            return {'code':'validation','message':str(exc)[:300]},422
        except (TypeError, KeyError):
            return {'code':'invalid'},422
        except psycopg.errors.NoDataFound:
            return {'code':'not_found'},404
        except psycopg.errors.CheckViolation as exc:
            full=getattr(exc.diag,'constraint_name',None)=='td10_capacity_limit' or (exc.diag.message_primary or '').startswith('This class session is full')
            return {'code':'capacity' if full else 'check'},422
        except psycopg.IntegrityError:
            return {'code':'integrity'},422
        except psycopg.Error:
            return {'code':'unavailable'},503

    return app
