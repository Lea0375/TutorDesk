"""TD-23: deterministic reference-sized FICTIONAL data for dedicated demo databases.

Run only with --allow-demo-seed; credentials come from TUTORDESK_DEMO_PASSWORD.
Refuses databases containing any non-seed center/enrollment. Never deletes records.
The same IDs are used in the main DB and the separately owned Billing DB.
"""
import argparse
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import os
from pathlib import Path
import sys
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from werkzeug.security import generate_password_hash


def identity(*parts):
    return uuid5(NAMESPACE_URL,'tutordesk-reference-v1/'+ '/'.join(map(str,parts)))


CENTERS=(identity('center',0),identity('center',1))


def dataset(today=None):
    today=today or datetime.now(ZoneInfo('Asia/Beirut')).date()
    # Twelve calendar months including the current month, with an upcoming installment.
    last=today.year*12+today.month
    months=[date((n-1)//12,(n-1)%12+1,1) for n in range(last-11,last+1)]
    return dict(today=today,months=months,centers=[dict(id=CENTERS[i],name=name,students=500 if i==0 else 10,
                classes=50 if i==0 else 2,staff=10 if i==0 else 3)
                for i,name in enumerate(('Jounieh Learning Center · Reference Demo','Beirut Study House · Reference Demo'))])


def seed_main(url,password,today=None):
    data=dataset(today)
    password_hash=generate_password_hash(password)
    with psycopg.connect(url) as conn:
        conn.execute('SELECT pg_advisory_xact_lock(430,23)')
        if conn.execute('SELECT 1 FROM centers WHERE id NOT IN (%s,%s) LIMIT 1',CENTERS).fetchone():
            raise ValueError('Demo seeding requires a dedicated empty or reference-demo database.')
        for index,center in enumerate(data['centers']):
            cid=center['id'];prefix='jounieh' if index==0 else 'beirut'
            conn.execute('INSERT INTO centers(id,name) VALUES(%s,%s) ON CONFLICT(id) DO NOTHING',(cid,center['name']))
            for n in range(center['staff']):
                sid=identity(cid,'staff',n);role=('owner_manager','attendance_staff','billing_staff')[n%3]
                login=f'{prefix}.staff{n+1}@demo.tutordesk.test'
                conn.execute('''INSERT INTO staff(id,center_id,full_name,email,role,access_role)
                    VALUES(%s,%s,%s,%s,'staff',%s) ON CONFLICT(id) DO NOTHING''',
                    (sid,cid,('Maya Haddad' if n==0 else f'Demo Team Member {n+1}'),login,role))
                conn.execute('''INSERT INTO staff_credentials(center_id,staff_id,login_name,password_hash)
                    VALUES(%s,%s,%s,%s) ON CONFLICT(staff_id) DO NOTHING''',(cid,sid,login,password_hash))
            for n in range(center['classes']):
                klass=identity(cid,'class',n);weekday=n%6+1
                conn.execute('''INSERT INTO classes(id,center_id,name,subject,level,max_enrollment,weekday,
                    start_time,end_time,start_date,end_date) VALUES(%s,%s,%s,%s,'Bac',20,%s,'16:00','17:30',%s,%s)
                    ON CONFLICT(id) DO NOTHING''',(klass,cid,f'{("Mathematics","Physics","Biology","French","English")[n%5]} · Group {n+1}',
                    ('Mathematics','Physics','Biology','French','English')[n%5],weekday,data['months'][0],data['today']+timedelta(days=90)))
                first=data['today']-timedelta(days=21)
                first+=timedelta(days=(weekday-(first.weekday()+1)%7)%7)
                for week in range(16):
                    day=first+timedelta(weeks=week)
                    starts=datetime.combine(day,time(16),ZoneInfo('Asia/Beirut'))
                    conn.execute('''INSERT INTO class_occurrences(id,center_id,class_id,starts_at,ends_at)
                        VALUES(%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING''',
                        (identity(klass,'occurrence',week),cid,klass,starts,starts+timedelta(minutes=90)))
            for n in range(center['students']):
                family=identity(cid,'family',n//2);student=identity(cid,'student',n);klass=identity(cid,'class',n%center['classes'])
                enrollment=identity(cid,'enrollment',n)
                currency='USD' if n%2==0 else 'LBP';amount=Decimal('1200') if currency=='USD' else Decimal('120000000')
                conn.execute('''INSERT INTO families(id,center_id,parent_name,email,phone,preferred_language)
                    VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING''',
                    (family,cid,f'Demo Parent {n//2+1}',f'{prefix}.family{n//2+1}@demo.tutordesk.test','70000000',('en','fr','ar')[(n//2)%3]))
                conn.execute('''INSERT INTO students(id,center_id,family_id,first_name,last_name)
                    VALUES(%s,%s,%s,%s,'Demo') ON CONFLICT(id) DO NOTHING''',(student,cid,family,f'Student {n+1:03d}'))
                conn.execute('''INSERT INTO enrollments(id,center_id,class_id,student_id,tuition_currency,tuition_amount,enrolled_on)
                    VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING''',
                    (enrollment,cid,klass,student,currency,amount,data['months'][0]))
                conn.execute('''INSERT INTO family_accounts(id,center_id,family_id,login_name,password_hash)
                    VALUES(%s,%s,%s,%s,%s) ON CONFLICT(center_id,family_id) DO NOTHING''',
                    (identity(family,'account'),cid,family,f'{prefix}.family{n//2+1}@demo.tutordesk.test',password_hash))
                if n<3:
                    conn.execute('''INSERT INTO attendance(id,center_id,occurrence_id,student_id,status)
                        VALUES(%s,%s,%s,%s,'absent') ON CONFLICT(occurrence_id,student_id) DO NOTHING''',
                        (identity(student,'absence'),cid,identity(klass,'occurrence',0),student))
                seed_plan(conn,cid,enrollment,family,student,currency,amount,data['months'],False)
        # Explicit fixture ownership: only Maya staff1 in Jounieh can open Beirut.
        conn.execute('INSERT INTO owner_center_access(center_id,owner_staff_id,target_staff_id) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',
                     (CENTERS[0],identity(CENTERS[0],'staff',0),identity(CENTERS[1],'staff',0)))
    return reference_counts(url)


def seed_plan(conn,cid,enrollment,family,student,currency,amount,months,billing):
    if billing:
        conn.execute('''INSERT INTO billing_enrollments(id,center_id,family_id,student_id,tuition_currency,tuition_amount)
            VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING''',(enrollment,cid,family,student,currency,amount))
    plan=identity(enrollment,'plan')
    last=months[-1];period_end=(date(last.year+1,1,1) if last.month==12 else date(last.year,last.month+1,1))-timedelta(days=1)
    exists=conn.execute('SELECT 1 FROM tuition_plans WHERE center_id=%s AND id=%s',(cid,plan)).fetchone()
    if exists:
        return  # Never touch an existing/paid plan or reset demo edits.
    conn.execute('''INSERT INTO tuition_plans(id,center_id,enrollment_id,currency,agreed_amount,period_start,period_end)
        VALUES(%s,%s,%s,%s,%s,%s,%s)''',(plan,cid,enrollment,currency,amount,months[0],period_end))
    for seq,month in enumerate(months,1):
        conn.execute('''INSERT INTO installments(id,center_id,tuition_plan_id,seq_no,currency,amount,due_date)
            VALUES(%s,%s,%s,%s,%s,%s,%s)''',(identity(plan,seq),cid,plan,seq,currency,amount/12,month.replace(day=28)))
    payment=identity(enrollment,'payment');paid=amount/24
    conn.execute('''INSERT INTO payments(id,center_id,submission_id,family_id,currency,amount,channel,received_on)
        VALUES(%s,%s,%s,%s,%s,%s,'cash',%s)''',(payment,cid,identity(payment,'submission'),family,currency,paid,months[0].replace(day=28)))
    conn.execute('''INSERT INTO payment_allocations(id,center_id,payment_id,installment_id,currency,amount)
        VALUES(%s,%s,%s,%s,%s,%s)''',(identity(payment,'allocation'),cid,payment,identity(plan,1),currency,paid))


def seed_billing(url,today=None):
    data=dataset(today)
    with psycopg.connect(url) as conn:
        conn.execute('SELECT pg_advisory_xact_lock(430,23)')
        if conn.execute('SELECT 1 FROM billing_enrollments WHERE center_id NOT IN (%s,%s) LIMIT 1',CENTERS).fetchone():
            raise ValueError('Billing demo database contains non-demo records; refusing to seed.')
        for center in data['centers']:
            cid=center['id']
            for n in range(center['students']):
                currency='USD' if n%2==0 else 'LBP';amount=Decimal('1200') if currency=='USD' else Decimal('120000000')
                seed_plan(conn,cid,identity(cid,'enrollment',n),identity(cid,'family',n//2),identity(cid,'student',n),currency,amount,data['months'],True)


def reference_counts(url):
    with psycopg.connect(url) as conn:
        cid=CENTERS[0]
        return dict(students=conn.execute("SELECT count(DISTINCT student_id) FROM enrollments WHERE center_id=%s AND status='confirmed'",(cid,)).fetchone()[0],
                    classes=conn.execute('SELECT count(*) FROM classes WHERE center_id=%s',(cid,)).fetchone()[0],
                    staff=conn.execute('SELECT count(*) FROM staff WHERE center_id=%s',(cid,)).fetchone()[0],
                    billing_months=conn.execute("SELECT count(DISTINCT date_trunc('month',due_date)) FROM installments WHERE center_id=%s",(cid,)).fetchone()[0])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-demo-seed',action='store_true')
    args=parser.parse_args()
    password=os.getenv('TUTORDESK_DEMO_PASSWORD','');url=os.getenv('DATABASE_URL','');billing=os.getenv('BILLING_DATABASE_URL','')
    if not args.allow_demo_seed or not url or not 12<=len(password)<=256:
        parser.error('Use --allow-demo-seed, a dedicated DATABASE_URL, and TUTORDESK_DEMO_PASSWORD (12–256 characters).')
    if billing and billing==url:
        parser.error('Main and Billing must use separate databases.')
    try:
        counts=seed_main(url,password)
        if billing:seed_billing(billing)
    except (psycopg.Error,ValueError):
        raise SystemExit('Reference seed failed. Check migrations and use dedicated demo databases. No credentials were printed.') from None
    print('Reference demo ready:',counts)
    print('Accounts: jounieh.staff1@demo.tutordesk.test (manager), jounieh.staff2@demo.tutordesk.test (attendance), jounieh.staff3@demo.tutordesk.test (billing), jounieh.family1@demo.tutordesk.test (parent).')
    print('Beirut equivalents use beirut. Password is the private TUTORDESK_DEMO_PASSWORD value. Existing credentials were not changed.')


if __name__=='__main__':
    main()
