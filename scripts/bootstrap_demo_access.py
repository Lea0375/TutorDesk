"""Set up the two explicitly authorized Maya demo centers, without resetting data.

Only the trusted bootstrap login configured by the deployer is considered, and
only when that account is the existing Maya Haddad Owner/Manager. No name-based
permission is used during sign-in or normal requests: an explicit access grant
is stored once. Other staff receive no additional access.
"""
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tutordesk_app.auth_store import StaffRepository
from tutordesk_app.account_store import AccountStore
from uuid import uuid5,NAMESPACE_URL
import secrets
from werkzeug.security import generate_password_hash
import psycopg

def main():
    if os.getenv('IDENTITY_URL') or os.getenv('ACADEMIC_URL'):return
    url=os.getenv('DATABASE_URL');login=os.getenv('TUTORDESK_OWNER_USERNAME','').strip().lower()
    if not url or not login:return
    staff=StaffRepository(url);data=AccountStore(url)
    with data.connect() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(430,35)')
        owner=conn.execute("SELECT s.id,s.center_id,s.full_name,s.email,s.access_role,s.auth_version FROM staff s JOIN staff_credentials c ON c.staff_id=s.id WHERE c.login_name=%s AND s.is_active AND s.access_role='owner_manager'",(login,)).fetchone()
        if not owner or owner['full_name'].strip().casefold()!='maya haddad':return
        if conn.execute('SELECT 1 FROM demo_setup_receipts WHERE center_id=%s',(owner['center_id'],)).fetchone():return
        if not conn.execute('SELECT 1 FROM owner_center_access WHERE owner_staff_id=%s',(owner['id'],)).fetchone():
            data.create_center(owner,'Beirut Tutoring Center')
    for login,role,label in [('demo.attendance','attendance_staff','Demo Attendance Staff'),('demo.billing','billing_staff','Demo Billing Staff')]:
        if not staff.credential(login):
            try:
                staff.create_staff(owner,dict(full_name=label,email=login+'@tutordesk.test',username=login,access_role=role,password_hash=generate_password_hash(secrets.token_urlsafe(32))))
            except psycopg.IntegrityError:
                print('A demo staff sign-in name was already reserved; existing account retained.')
    family=uuid5(NAMESPACE_URL,'tutordesk-live-demo-family/'+str(owner['center_id']))
    student=uuid5(NAMESPACE_URL,'tutordesk-live-demo-student/'+str(owner['center_id']))
    with data.connect() as conn:
        conn.execute("INSERT INTO families(id,center_id,parent_name,email,preferred_language) VALUES(%s,%s,'Demo Test Family','demo.parent@tutordesk.test','en') ON CONFLICT DO NOTHING",(family,owner['center_id']))
        conn.execute("INSERT INTO students(id,center_id,family_id,first_name,last_name) VALUES(%s,%s,%s,'Demo','Student') ON CONFLICT DO NOTHING",(student,owner['center_id'],family))
        conn.execute('INSERT INTO family_accounts(center_id,family_id,login_name,password_hash) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',(owner['center_id'],family,'demo.parent',generate_password_hash(secrets.token_urlsafe(32))))
        conn.execute('INSERT INTO demo_setup_receipts(center_id) VALUES(%s) ON CONFLICT DO NOTHING',(owner['center_id'],))
    print('Maya demo owner center access is ready; existing records were preserved.')

if __name__=='__main__':main()
