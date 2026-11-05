"""TD-5 actual Flask + PostgreSQL isolation checks; executed by CI after TD-4."""
import os
from uuid import uuid4
import pytest
from werkzeug.security import generate_password_hash
from tutordesk_app import create_app
from tutordesk_app.auth_store import StaffRepository
from tutordesk_app.center_store import RESOURCES
from test_auth import PASSWORD,csrf,signin

pytestmark=pytest.mark.skipif(not os.getenv('DATABASE_URL'),reason='Requires real PostgreSQL with migrations 001–005.')


def seed_business(repo,center,tag):
    ids={r:uuid4() for r in RESOURCES}
    with repo.connect() as conn:
        conn.execute("INSERT INTO families(id,center_id,parent_name,phone,preferred_language) VALUES(%s,%s,%s,'71111111','en')",
                     (ids['families'],center,tag))
        conn.execute("INSERT INTO students(id,center_id,family_id,first_name,last_name) VALUES(%s,%s,%s,%s,'Student')",
                     (ids['students'],center,ids['families'],tag))
        conn.execute("""INSERT INTO classes(id,center_id,name,max_enrollment,weekday,start_time,end_time,start_date)
            VALUES(%s,%s,%s,20,4,'16:00','17:00','2026-10-01')""",(ids['classes'],center,tag))
        conn.execute("""INSERT INTO class_occurrences(id,center_id,class_id,starts_at,ends_at)
            VALUES(%s,%s,%s,'2026-11-05 16:00+02','2026-11-05 17:00+02')""",(ids['occurrences'],center,ids['classes']))
        conn.execute("""INSERT INTO enrollments(id,center_id,class_id,student_id,tuition_currency,tuition_amount,enrolled_on)
            VALUES(%s,%s,%s,%s,'USD',100,'2026-10-01')""",(ids['enrollments'],center,ids['classes'],ids['students']))
        conn.execute("INSERT INTO attendance(id,center_id,occurrence_id,student_id,status) VALUES(%s,%s,%s,%s,'absent')",
                     (ids['attendance'],center,ids['occurrences'],ids['students']))
        conn.execute("INSERT INTO makeups(id,center_id,student_id,missed_attendance_id,status) VALUES(%s,%s,%s,%s,'pending')",
                     (ids['makeups'],center,ids['students'],ids['attendance']))
        conn.execute("""INSERT INTO tuition_plans(id,center_id,enrollment_id,currency,agreed_amount,period_start,period_end)
            VALUES(%s,%s,%s,'USD',100,'2026-11-01','2026-11-30')""",(ids['tuition-plans'],center,ids['enrollments']))
        conn.execute("""INSERT INTO installments(id,center_id,tuition_plan_id,seq_no,currency,amount,due_date)
            VALUES(%s,%s,%s,1,'USD',100,'2026-11-01')""",(ids['installments'],center,ids['tuition-plans']))
        conn.execute("""INSERT INTO payments(id,center_id,submission_id,family_id,currency,amount,channel,received_on)
            VALUES(%s,%s,%s,%s,'USD',10,'cash','2026-11-01')""",(ids['payments'],center,uuid4(),ids['families']))
        conn.execute("""INSERT INTO payment_allocations(id,center_id,payment_id,installment_id,currency,amount)
            VALUES(%s,%s,%s,%s,'USD',10)""",(ids['allocations'],center,ids['payments'],ids['installments']))
    return ids


@pytest.fixture
def two_centers():
    repo=StaffRepository(os.environ['DATABASE_URL']);centers=[]
    password_hash=generate_password_hash(PASSWORD)
    data={}
    try:
        for tag in ('A-visible','B-private'):
            username='scope.'+uuid4().hex
            _,center=repo.bootstrap_owner(tag+' Owner',tag+'@example.test',username,password_hash,center_name=tag+' Center')
            centers.append(center)
            data[tag]=dict(center=center,username=username,ids=seed_business(repo,center,tag))
        app=create_app({'TESTING':True,'SECRET_KEY':'test-cookie-key','AUTH_REPOSITORY':repo})
        yield app,repo,data['A-visible'],data['B-private']
    finally:
        with repo.connect() as conn:
            for center in centers:
                for table in ('payment_allocations','makeups','attendance','installments','tuition_plans','payments',
                              'enrollments','students','families','class_occurrences','classes','staff_sessions','staff_credentials','staff'):
                    conn.execute(f'DELETE FROM {table} WHERE center_id=%s',(center,))
                conn.execute('DELETE FROM centers WHERE id=%s',(center,))


@pytest.mark.parametrize('resource',list(RESOURCES))
def test_real_lists_and_foreign_direct_ids(two_centers,resource):
    app,_,a,b=two_centers;client=app.test_client();signin(client,a['username'])
    result=client.get('/api/'+resource)
    assert result.status_code==200,result.data
    assert [r['id'] for r in result.json['items']]==[str(a['ids'][resource])]
    denied=client.get(f"/api/{resource}/{b['ids'][resource]}")
    missing=client.get(f'/api/{resource}/{uuid4()}')
    assert denied.status_code==missing.status_code==404
    assert denied.json==missing.json=={'error':'Not found.'}


def test_real_center_a_billing_and_direct_family_receipt(two_centers):
    app,_,a,b=two_centers;client=app.test_client();signin(client,a['username'])
    page=client.get('/billing')
    assert page.status_code==200 and b'A-visible' in page.data and b'B-private' not in page.data
    assert b'90.00' in page.data
    assert client.get(f"/billing/families/{a['ids']['families']}").status_code==200
    denied=client.get(f"/billing/families/{b['ids']['families']}")
    assert denied.status_code==404 and b'B-private' not in denied.data
    assert client.get(f"/enrollments/{b['ids']['enrollments']}").status_code==404


@pytest.mark.parametrize('resource,values,column',[('families',{'parent_name':'Changed'},'parent_name'),
    ('students',{'first_name':'Changed'},'first_name'),('classes',{'max_enrollment':30},'max_enrollment')])
def test_real_writes_never_touch_foreign_records(two_centers,resource,values,column):
    app,repo,a,b=two_centers;client=app.test_client();signin(client,a['username']);token=csrf(client,'/workspace')
    denied=client.patch(f"/api/{resource}/{b['ids'][resource]}",json=values,headers={'X-CSRF-Token':token})
    assert denied.status_code==404
    from tutordesk_app.center_store import CenterRepository
    foreign=CenterRepository(os.environ['DATABASE_URL'],b['center']).get_record(resource,b['ids'][resource])
    assert foreign[column]!=values[column]
    assert client.patch(f"/api/{resource}/{a['ids'][resource]}",json=values,headers={'X-CSRF-Token':token}).status_code==200


def test_real_foreign_enrollment_destination_creates_nothing(two_centers):
    app,repo,a,b=two_centers;client=app.test_client();signin(client,a['username'])
    with repo.connect() as conn:
        before=conn.execute('SELECT count(*) AS n FROM enrollments WHERE center_id=%s',(a['center'],)).fetchone()['n']
    response=client.post('/enrollment',data={'csrf':csrf(client,'/enrollment'),'first_name':'Rejected','last_name':'Student',
        'parent_name':'Rejected Parent','phone':'71222222','email':'','tuition_amount':'100','currency':'USD','language':'en',
        'occurrence_id':str(b['ids']['occurrences'])})
    assert response.status_code==404
    with repo.connect() as conn:
        assert conn.execute('SELECT count(*) AS n FROM enrollments WHERE center_id=%s',(a['center'],)).fetchone()['n']==before
        assert conn.execute("SELECT count(*) AS n FROM students WHERE center_id=%s AND first_name='Rejected'",(a['center'],)).fetchone()['n']==0
