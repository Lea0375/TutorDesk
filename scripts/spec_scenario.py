"""TD-33: execute the specification's six-step example through real service APIs.

Explicitly opt-in; creates fictional records in a reference-demo center. No SQL,
database reset, real email, or payment transfer is performed. Money is checked
as of 11 October 2026; makeup availability uses an upcoming lesson.
"""
import argparse
from datetime import date,datetime,timedelta
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo

import jwt

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tutordesk_app.service_wire import pack,unpack
from tutordesk_app.notices import compose


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-demo-scenario',action='store_true',required=True)
    parser.parse_args()
    password=os.environ['TUTORDESK_DEMO_PASSWORD']
    secret=os.environ['TUTORDESK_JWT_SECRET']
    urls={name:os.environ[name+'_URL'].rstrip('/') for name in ('ACADEMIC','IDENTITY','BILLING','DOCUMENTS')}
    if len(secret)<32 or not 12<=len(password)<=256:
        raise SystemExit('Configure private demo credentials before running this scenario')

    def request(service,path,body=None,actor=None,expected=200):
        if service=='IDENTITY':
            claims={'sub':'website','aud':'identity','iss':'tutordesk-web','exp':int(time.time())+60}
        else:
            claims={'sub':str(actor['id']),'center_id':str(actor['center_id']),
                    'role':'manager','exp':int(time.time())+60}
        token=jwt.encode(claims,secret,algorithm='HS256')
        req=Request(urls[service]+path,data=json.dumps(pack(body)).encode() if body is not None else None,
                    headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},
                    method='POST' if body is not None else 'GET')
        try:
            with urlopen(req,timeout=8) as response:status,value=response.status,unpack(json.load(response))
        except HTTPError as exc:status,value=exc.code,unpack(json.load(exc))
        assert status==expected,(service,path,status,value)
        return value

    token=request('IDENTITY','/v1/staff/login',{
        'username':'jounieh.staff1@demo.tutordesk.test','password':password})['result']
    assert token,'Reference-demo manager sign-in failed'
    actor=request('IDENTITY','/v1/staff/resolve',{'token':token})['result']
    assert actor and actor['access_role']=='owner_manager' and 'Reference Demo' in actor['center_name'], 'Refusing to write outside a reference-demo center'

    def academic(resource,operation,*args):
        return request('ACADEMIC',f'/v1/{resource}/{operation}',{'args':args},actor)['result']

    def make_class(name,start,capacity):
        form={'name':name,'subject':'TD33 Mathematics','level':'Bac','max_enrollment':str(capacity),
              'weekday':str((start.weekday()+1)%7),'start_time':'16:00','end_time':'17:30',
              'start_date':start.isoformat(),'end_date':(start+timedelta(days=21)).isoformat()}
        row,created=academic('classes','create_class',uuid4(),form)
        assert created
        available=academic('center','availability')
        sessions=[s for s in available if s['class_id']==row['id']]
        assert sessions
        return row,sessions

    # 1. One available seat becomes zero after confirming an enrollment.
    source,sessions=make_class('Demo scenario — Mathematics (last seat)',date(2026,10,1),1)
    occurrence=sessions[0]['occurrence_id']
    assert sessions[0]['available_places']==1
    enrollment=academic('center','enroll',{
        'submission_id':uuid4(),'occurrence_id':occurrence,'first_name':'Nour','last_name':'Demo',
        'parent_name':'Nadine Demo','phone':'70000000','email':'td33.family@demo.tutordesk.test',
        'tuition_amount':Decimal('100.00'),'currency':'USD','language':'fr'})
    available=academic('center','availability')
    assert next(s for s in available if s['occurrence_id']==occurrence)['available_places']==0
    details=academic('plans','enrollment',enrollment)
    family_id,student_id=details['family_id'],details['student_id']
    print('PASS 1: last-seat enrollment confirmed; availability = 0')

    # 2. Register the Academic reference with Billing and save the exact plan.
    request('BILLING','/enrollments',{'enrollment_id':str(enrollment),'family_id':str(family_id),
        'student_id':str(student_id),'currency':'USD','tuition_amount':'100'},actor,201)
    request('BILLING','/tuition-plans',{'enrollment_id':str(enrollment),'currency':'USD','agreed_amount':'100',
        'period_start':'2026-10-01','period_end':'2026-10-31',
        'installments':[{'amount':'60','currency':'USD','due_date':'2026-10-10'},
                        {'amount':'40','currency':'USD','due_date':'2026-10-25'}]},actor,201)
    installments=request('BILLING',f'/families/{family_id}/installments',actor=actor)
    assert sorted(Decimal(i['amount']) for i in installments)==[Decimal('40'),Decimal('60')]
    first=next(i['installment_id'] for i in installments if Decimal(i['amount'])==60)
    print('PASS 2: USD 100 plan saved as USD 60 + USD 40')

    # 3. Explicit absence and a compatible upcoming makeup; retry stays one booking.
    missed=sessions[1]['occurrence_id']
    counts=academic('attendance','save',missed,{str(student_id):'absent'},actor['id'])
    assert counts['absent']==1
    roster=academic('attendance','lesson',missed)['roster']
    absence=next(r['attendance_id'] for r in roster if r['student_id']==student_id)
    future=(datetime.now(ZoneInfo('Asia/Beirut'))+timedelta(days=2)).date()
    target,destinations=make_class('Demo scenario — Mathematics makeup',future,1)
    destination=destinations[0]['occurrence_id']
    candidates=academic('makeups','details',absence)['candidates']
    assert any(c['occurrence_id']==destination for c in candidates)
    booked=academic('makeups','book',absence,destination)
    replay=academic('makeups','book',absence,destination)
    assert booked['outcome']=='booked' and replay['outcome']=='existing' and booked['makeup_id']==replay['makeup_id']
    print('PASS 3: explicit absence linked to one compatible makeup')

    # 4. Record USD 30 received through Whish; the same submission is not duplicated.
    payment={'submission_id':str(uuid4()),'family_id':str(family_id),'amount':'30','currency':'USD',
             'channel':'whish','received_on':'2026-10-10','allocations':[{'installment_id':first,'amount':'30'}]}
    receipt=request('BILLING','/payments',payment,actor,201)
    replay=request('BILLING','/payments',payment,actor,200)
    assert receipt['payment']['id']==replay['payment']['id']
    assert receipt['payment']['channel']=='whish' and Decimal(receipt['payment']['amount'])==30
    print('PASS 4: USD 30 Whish payment recorded once and allocated')

    # 5. Use the API's explicit historical date, not the machine's current date.
    balance=request('BILLING',f'/families/{family_id}/balance?as_of=2026-10-11',actor=actor)
    usd=balance['currencies']['USD']
    assert Decimal(usd['outstanding'])==70 and Decimal(usd['overdue'])==30
    print('PASS 5: on 11 October, USD 30 overdue / USD 70 outstanding')

    # 6. Use the saved French preference and the actual notice composer, then
    # persist the draft in Documents. This does not send a real message.
    family=academic('families','family_profile',family_id)['family']
    language,body=compose('fee',family,actor['center_name'],[
        {'currency':'USD','remaining':Decimal(usd['outstanding']),'overdue':Decimal(usd['overdue'])}])
    assert language=='fr' and 'Bonjour' in body and 'restant dû' in body and 'en retard' in body
    assert '70.00' in body and '30.00' in body
    notice=request('DOCUMENTS',f'/families/{family_id}/notices',{
        'kind':'fee','language':language,'body':body,'recipient_name':family['parent_name'],
        'recipient_phone':family['phone'],'recipient_email':family['email']},actor,201)
    saved=request('DOCUMENTS',f"/families/{family_id}/notices/{notice['id']}",actor=actor)
    assert saved['language']=='fr' and saved['status']=='draft' and saved['body']==body
    print('PASS 6: French reminder prepared and saved as Draft in Documents')
    request('IDENTITY','/v1/staff/revoke',{'token':token})
    print('PASS TD-33: all six specification steps completed through the four service APIs')


if __name__=='__main__':main()
