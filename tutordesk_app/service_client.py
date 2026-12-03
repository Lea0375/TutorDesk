"""Bounded HTTP calls. Configured service failures never fall back to old tables."""
import json
import os
import time
from types import SimpleNamespace
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

from flask import current_app,g,session,has_app_context
import jwt
import psycopg
from .service_wire import pack,unpack

ROLES={'owner_manager':'manager','attendance_staff':'attendance','billing_staff':'billing'}


def configured(service):
    value=current_app.config.get(service+'_URL') if has_app_context() else None
    return bool(value or os.environ.get(service+'_URL'))


class CapacityError(psycopg.errors.CheckViolation):
    @property
    def diag(self):
        return SimpleNamespace(constraint_name='td10_capacity_limit',message_primary='This class session is full')


def call(service,path,body,actor=None):
    base=(current_app.config.get(service+'_URL') or os.environ.get(service+'_URL','')).rstrip('/')
    secret=current_app.config.get('SERVICE_JWT_SECRET') or os.environ.get('TUTORDESK_JWT_SECRET','')
    if not base or len(secret)<32:raise psycopg.OperationalError('Service is not configured')
    claims={'sub':'website','aud':'identity','iss':'tutordesk-web','exp':int(time.time())+60}
    if service=='ACADEMIC':
        actor=actor or getattr(g,'staff',None)
        if actor:
            claims={'sub':str(actor['id']),'center_id':str(actor['center_id']),
                    'role':ROLES[actor['access_role']],'exp':int(time.time())+60}
        elif getattr(g,'family',None):
            family=g.family
            claims={'sub':str(family['id']),'center_id':str(family['center_id']),
                    'family_id':str(family['family_id']),'role':'family','exp':int(time.time())+60}
        else:raise PermissionError
    token=jwt.encode(claims,secret,algorithm='HS256')
    req=Request(base+path,data=json.dumps(pack(body)).encode(),method='POST',
                headers={'Content-Type':'application/json','Authorization':'Bearer '+token})
    try:
        transport=current_app.config.get(service+'_TRANSPORT')
        if transport:
            status,answer=transport(path,token,pack(body))
        else:
            try:
                with urlopen(req,timeout=4) as response:
                    status,answer=response.status,json.load(response)
            except HTTPError as exc:
                status,answer=exc.code,json.load(exc)
    except (URLError,TimeoutError,OSError,ValueError,KeyError,TypeError):
        raise psycopg.OperationalError('Service unavailable') from None
    if status==200:return unpack(answer.get('result'))
    code=answer.get('code')
    if status==503 or status>=500:raise psycopg.OperationalError('Service unavailable')
    if status in (401,403):raise PermissionError
    if status==404:raise LookupError
    if code=='validation':raise ValueError(str(answer.get('message') or 'Check the submitted details.')[:300])
    if code=='class_form':
        from .class_store import ClassFormError
        raise ClassFormError(answer['fields'])
    if code=='roster':
        from .attendance_store import RosterError
        raise RosterError(answer.get('message','status'))
    if code=='capacity':raise CapacityError('Class is full')
    if code=='check':raise psycopg.errors.CheckViolation('Change rejected by booking rules')
    if code=='integrity':raise psycopg.IntegrityError('Check the linked details')
    raise ValueError('Invalid service request')


class AcademicStore:
    resource=''
    def __init__(self,url,center_id,*args):
        self.center_id=center_id
    def __getattr__(self,name):
        if name.startswith('_'):raise AttributeError(name)
        def invoke(*args,**kwargs):
            if name=='practice_roster':args=()
            return call('ACADEMIC',f'/v1/{self.resource}/{name}',{'args':args,'kwargs':kwargs})
        return invoke


def academic_factory(resource):
    return type('Academic'+resource.title(),(AcademicStore,),{'resource':resource})


class IdentityRepository:
    def __init__(self,kind):self.kind=kind
    def authenticate(self,username,password):
        return call('IDENTITY',f'/v1/{self.kind}/login',{'username':username,'password':password})
    def resolve(self,token):return call('IDENTITY',f'/v1/{self.kind}/resolve',{'token':token})
    def revoke(self,token):return call('IDENTITY',f'/v1/{self.kind}/revoke',{'token':token})
    def owner(self,operation,*args):
        return call('IDENTITY','/v1/owner/'+operation,{'session':session.get('auth_token',''),'active_staff_id':session.get('active_staff_id'),'args':args})
    def list_staff(self,center):return self.owner('list_staff')
    def create_staff(self,actor,details):return self.owner('create_staff',details)
    def assign_role(self,actor,target,role):return self.owner('assign_role',target,role)
    def family(self,center,identity):
        result=call('ACADEMIC','/v1/families/family_profile',{'args':[identity]})
        return result['family'] if result else None
    def provision(self,actor,identity,login_name,password_hash):
        return self.owner('provision_family',identity,login_name,password_hash)


def configure_services(app):
    if app.config.get('ACADEMIC_URL') or os.environ.get('ACADEMIC_URL'):
        mapping={'CENTER_REPOSITORY_FACTORY':'center','CLASS_STORE_FACTORY':'classes',
                 'FAMILY_STORE_FACTORY':'families','ATTENDANCE_STORE_FACTORY':'attendance',
                 'MAKEUP_STORE_FACTORY':'makeups','RECOVERY_STORE_FACTORY':'recovery',
                 'FAMILY_PORTAL_STORE_FACTORY':'portal','PLAN_ENROLLMENTS_FACTORY':'plans',
                 'OVERDUE_NAMES_FACTORY':'names','MANAGEMENT_STORE_FACTORY':'management'}
        for key,resource in mapping.items():app.config.setdefault(key,academic_factory(resource))
    if app.config.get('IDENTITY_URL') or os.environ.get('IDENTITY_URL'):
        app.config.setdefault('AUTH_REPOSITORY',IdentityRepository('staff'))
        app.config.setdefault('FAMILY_AUTH_REPOSITORY',IdentityRepository('family'))
