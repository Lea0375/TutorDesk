"""Real HTTP acceptance checks for the isolated fictional microservices stack."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
import time
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from uuid import uuid4
from zoneinfo import ZoneInfo

import jwt
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.smoke_hosted import verify
from tutordesk_app.service_wire import pack,unpack


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--read-only',action='store_true');args=parser.parse_args()
    password=os.environ['TUTORDESK_DEMO_PASSWORD'];secret=os.environ['TUTORDESK_JWT_SECRET']
    # Rollout status describes pod readiness; cluster service routing may update
    # just afterwards. Wait for readiness through the same network path as web.
    # Actual acceptance requests and booking writes below are never retried.
    deadline=time.monotonic()+45
    consecutive=0
    while consecutive<2:
        healthy=True
        for name in ('ACADEMIC','IDENTITY','BILLING','DOCUMENTS'):
            try:
                with urlopen(os.environ[name+'_URL']+'/health/ready',timeout=2) as response:
                    healthy=healthy and response.status==200
            except OSError:healthy=False
        consecutive=consecutive+1 if healthy else 0
        if time.monotonic()>deadline:raise RuntimeError('Service readiness timed out after pod replacement')
        if consecutive<2:time.sleep(1)
    def http(base,path,payload,token):
        request=Request(base+path,data=json.dumps(pack(payload)).encode(),method='POST',
                        headers={'Content-Type':'application/json','Authorization':'Bearer '+token})
        try:
            with urlopen(request,timeout=8) as response:return response.status,unpack(json.load(response))
        except HTTPError as exc:return exc.code,unpack(json.load(exc))
    website=jwt.encode({'sub':'website','aud':'identity','iss':'tutordesk-web','exp':int(time.time())+600},secret,algorithm='HS256')
    managers=[]
    for prefix in ('jounieh','beirut'):
        verify('http://127.0.0.1:5000',prefix+'.staff1@demo.tutordesk.test',password)
        verify('http://127.0.0.1:5000',prefix+'.family1@demo.tutordesk.test',password,True)
        code,answer=http(os.environ['IDENTITY_URL'],'/v1/staff/login',{'username':prefix+'.staff1@demo.tutordesk.test','password':password},website)
        assert code==200 and answer['result'],'Identity login failed'
        session=answer['result']
        code,answer=http(os.environ['IDENTITY_URL'],'/v1/staff/resolve',{'token':session},website)
        actor=answer['result'];assert code==200 and actor['access_role']=='owner_manager'
        token=jwt.encode({'sub':str(actor['id']),'center_id':str(actor['center_id']),'role':'manager','exp':int(time.time())+600},secret,algorithm='HS256')
        managers.append((actor,token,session))
    actor,token,session=managers[0]
    def academic(resource,operation,*values,auth=token,**kwargs):
        return http(os.environ['ACADEMIC_URL'],f'/v1/{resource}/{operation}',{'args':values,'kwargs':kwargs},auth)
    code,answer=academic('families','families_overview');assert code==200 and answer['result']
    family=answer['result'][0]['id']
    code,foreign=academic('families','family_profile',family,auth=managers[1][1]);assert code==200 and foreign['result'] is None,'Cross-center family leak'
    code,answer=academic('classes','list_classes');assert code==200 and len(answer['result'])>=50
    assert academic('center','connect')[0]==404,'Unsafe RPC method exposed'
    attendance=jwt.encode({'sub':str(actor['id']),'center_id':str(actor['center_id']),'role':'attendance','exp':int(time.time())+600},secret,algorithm='HS256')
    assert academic('names','all_families',auth=attendance)[0]==403,'Attendance gained billing access'
    # Exercise actual webpages needing Academic + Billing, beyond the generic smoke.
    from http.cookiejar import CookieJar
    from urllib.request import build_opener,HTTPCookieProcessor
    from urllib.parse import urlencode
    from scripts.smoke_hosted import CSRFParser
    browser=build_opener(HTTPCookieProcessor(CookieJar()))
    page=browser.open('http://127.0.0.1:5000/login').read().decode();csrf=CSRFParser();csrf.feed(page)
    browser.open(Request('http://127.0.0.1:5000/login',data=urlencode({'csrf':csrf.token,'username':'jounieh.staff1@demo.tutordesk.test','password':password}).encode()))
    for path in ('/classes/manage','/families',f'/families/{family}',f'/families/{family}/notices',f'/families/{family}/statement','/billing/overdue','/staff','/attendance','/makeups'):
        with browser.open('http://127.0.0.1:5000'+path) as response:
            assert response.status==200, 'Page failed: '+path
    if args.read_only:
        print('PASS: restarted four-service stack, both centers, manager/family sessions and all major pages')
        return
    # New class and last-seat race: all Academic work is one owner transaction.
    day=(datetime.now(ZoneInfo('Asia/Beirut'))+timedelta(days=1)).date()
    form={'name':'CI microservice last-seat check','subject':'Mathematics','level':'Bac',
          'max_enrollment':'1','weekday':str((day.weekday()+1)%7),'start_time':'16:00','end_time':'17:00',
          'start_date':day.isoformat(),'end_date':(day+timedelta(days=14)).isoformat()}
    submission=uuid4()
    code,created=academic('classes','create_class',submission,form);assert code==200,created
    class_id=created['result'][0]['id'];assert created['result'][1] is True
    code,replay=academic('classes','create_class',submission,form);assert code==200 and replay['result'][1] is False
    code,available=academic('center','availability');assert code==200
    occurrence=next(r['occurrence_id'] for r in available['result'] if r['class_id']==class_id)
    fields={'occurrence_id':occurrence,'parent_name':'CI Fictional Parent','phone':'70000000','email':'ci@demo.tutordesk.test',
            'tuition_amount':Decimal('100.00'),'currency':'USD','language':'en','last_name':'Demo'}
    def enroll(n):return academic('center','enroll',dict(fields,submission_id=uuid4(),first_name='CI Student '+str(n)))
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(enroll,(1,2)))
    assert sorted(r[0] for r in results)==[200,422],results
    assert next(r[1]['code'] for r in results if r[0]==422)=='capacity'
    enrollment=next(r[1]['result'] for r in results if r[0]==200)
    code,receipt=academic('plans','enrollment',enrollment);assert code==200
    new_family=receipt['result']['family_id']
    # Provisioning a brand-new Academic family must work through the API.
    from werkzeug.security import generate_password_hash
    username='ci.family.'+str(uuid4())+'@demo.tutordesk.test'
    code,answer=http(os.environ['IDENTITY_URL'],'/v1/owner/provision_family',
        {'session':session,'args':[new_family,username,generate_password_hash(password)]},website)
    assert code==200,answer
    code,answer=http(os.environ['IDENTITY_URL'],'/v1/family/login',{'username':username,'password':password},website)
    assert code==200 and answer['result'],'Provisioned parent cannot log in'
    # Documents data is persisted in Documents, with service-side permissions.
    code,notice=http(os.environ['DOCUMENTS_URL'],f'/families/{family}/notices',
        {'kind':'fee','language':'en','body':'Fictional CI fee reminder','recipient_name':'Demo Parent','recipient_email':'demo@example.test'},token)
    assert code==201,notice
    import urllib.error
    path=f"/families/{family}/notices/{notice['id']}"
    for auth,expected in ((token,200),(attendance,403),(managers[1][1],404)):
        try:
            with urlopen(Request(os.environ['DOCUMENTS_URL']+path,headers={'Authorization':'Bearer '+auth}),timeout=5) as response:code=response.status
        except HTTPError as exc:code=exc.code
        assert code==expected, 'Documents authorization failed'
    # Identity rejects a last-owner demotion in the smaller demo center.
    other,_,other_session=managers[1]
    code,_=http(os.environ['IDENTITY_URL'],'/v1/owner/assign_role',{'session':other_session,'args':[other['id'],'attendance_staff']},website)
    assert code==422,'Last owner protection failed'
    print('PASS: four independent service APIs; all major pages; center/role isolation; idempotent class save; last-seat race; new parent provisioning; Documents fee permissions')


if __name__=='__main__':main()
