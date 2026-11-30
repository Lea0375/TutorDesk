"""Shared PostgreSQL fixtures for Sandro's TD-21/28/29/39 tests: the spec's TC-6.1 family
(USD 60 due yesterday + USD 40 due in 14 days, USD 30 Whish on the first), an LBP
installment for TC-6.3, and a second center that must stay invisible."""
from uuid import uuid4
from werkzeug.security import generate_password_hash
from tutordesk_app.auth_store import StaffRepository
from test_auth import PASSWORD

TABLES = ('parent_notices', 'payment_allocations', 'payments', 'installments', 'tuition_plans', 'attendance',
          'makeups', 'enrollments', 'class_occurrences', 'classes', 'students', 'families',
          'staff_sessions', 'staff_credentials', 'staff')


def make_center(repo, tag, language='fr', phone='+96170000000'):
    username = f'billing.{tag.lower()}.' + uuid4().hex[:10]
    _, center = repo.bootstrap_owner(f'{tag} Owner', f'{tag.lower()}@example.test', username,
                                     generate_password_hash(PASSWORD), center_name=f'{tag} Center')
    ids = dict(center=center, username=username, family=uuid4(), student=uuid4(), cls=uuid4(),
               enrollment=uuid4(), plan=uuid4(), first=uuid4(), second=uuid4(), payment=uuid4(),
               lbp_class=uuid4(), lbp_enrollment=uuid4(), lbp_plan=uuid4(), lbp_installment=uuid4())
    with repo.connect() as conn:
        conn.execute('INSERT INTO families(id,center_id,parent_name,phone,preferred_language) VALUES(%s,%s,%s,%s,%s)',
                     (ids['family'], center, f'Nour {tag}', phone, language))
        conn.execute("INSERT INTO students(id,center_id,family_id,first_name,last_name) VALUES(%s,%s,%s,'Sara','K')",
                     (ids['student'], center, ids['family']))
        for cls, name, weekday in ((ids['cls'], 'Math GS', 2), (ids['lbp_class'], 'Arabic Bac', 4)):
            conn.execute('''INSERT INTO classes(id,center_id,name,max_enrollment,weekday,start_time,end_time,start_date)
                VALUES(%s,%s,%s,20,%s,'16:00','17:30','2026-09-01')''', (cls, center, name, weekday))
        conn.execute('''INSERT INTO enrollments(id,center_id,class_id,student_id,tuition_currency,tuition_amount)
            VALUES(%s,%s,%s,%s,'USD',100),(%s,%s,%s,%s,'LBP',1000000)''',
                     (ids['enrollment'], center, ids['cls'], ids['student'],
                      ids['lbp_enrollment'], center, ids['lbp_class'], ids['student']))
        conn.execute('''INSERT INTO tuition_plans(id,center_id,enrollment_id,currency,agreed_amount,period_start,period_end)
            VALUES(%s,%s,%s,'USD',100,'2026-10-01','2026-10-31')''', (ids['plan'], center, ids['enrollment']))
        conn.execute('''INSERT INTO installments(id,center_id,tuition_plan_id,seq_no,currency,amount,due_date) VALUES
            (%s,%s,%s,1,'USD',60,(now() AT TIME ZONE 'Asia/Beirut')::date-1),
            (%s,%s,%s,2,'USD',40,(now() AT TIME ZONE 'Asia/Beirut')::date+14)''',
                     (ids['first'], center, ids['plan'], ids['second'], center, ids['plan']))
        conn.execute('''INSERT INTO payments(id,center_id,submission_id,family_id,currency,amount,channel,received_on,reference)
            VALUES(%s,%s,%s,%s,'USD',30,'whish',(now() AT TIME ZONE 'Asia/Beirut')::date-1,'WH-7731')''',
                     (ids['payment'], center, uuid4(), ids['family']))
        conn.execute('''INSERT INTO payment_allocations(center_id,payment_id,installment_id,currency,amount)
            VALUES(%s,%s,%s,'USD',30)''', (center, ids['payment'], ids['first']))
    return ids


def add_lbp_installment(repo, ids, amount=1000000):
    # The plan total is checked at commit (TD-3), so the plan and its installment go in together.
    with repo.connect() as conn:
        conn.execute('''INSERT INTO tuition_plans(id,center_id,enrollment_id,currency,agreed_amount,period_start,period_end)
            VALUES(%s,%s,%s,'LBP',%s,'2026-10-01','2026-10-31')''',
                     (ids['lbp_plan'], ids['center'], ids['lbp_enrollment'], amount))
        conn.execute('''INSERT INTO installments(id,center_id,tuition_plan_id,seq_no,currency,amount,due_date)
            VALUES(%s,%s,%s,1,'LBP',%s,(now() AT TIME ZONE 'Asia/Beirut')::date+3)''',
                     (ids['lbp_installment'], ids['center'], ids['lbp_plan'], amount))


def cleanup(repo, centers):
    with repo.connect() as conn:
        for center in centers:
            for table in TABLES:
                conn.execute(f'DELETE FROM {table} WHERE center_id=%s', (center,))


def staff_repo(url):
    return StaffRepository(url)
