"""Owner lifecycle, password privacy and authorization against real PostgreSQL."""
import os,secrets
from datetime import date
from uuid import uuid4
import pytest
import psycopg
from werkzeug.security import generate_password_hash,check_password_hash
from scripts.db_migrate import migrate
from scripts.seed_reference import seed_main,CENTERS,identity
from tutordesk_app import create_app
from tutordesk_app.auth_store import StaffRepository
from tutordesk_app.account_store import AccountStore
from tutordesk_app.management_store import ManagementStore
from tutordesk_app.class_store import ClassStore
from test_auth import MemoryStaff,signin,csrf

@pytest.fixture(scope='module')
def database():
    url=os.getenv('MANAGEMENT_DATABASE_URL')
    if not url:pytest.skip('Dedicated management test database is not configured')
    migrate(url);seed_main(url,'Management-fixture-only-password!')
    return url

@pytest.fixture
def context(database):
    staff=StaffRepository(database);data=AccountStore(database)
    actor=dict(id=identity(CENTERS[0],'staff',0),center_id=CENTERS[0],full_name='Maya Haddad',email='maya@demo.test',access_role='owner_manager',auth_version=1)
    return database,staff,data,actor


def test_unused_class_can_be_edited_archived_restored_and_deleted(context):
    url,_,_,actor=context;data=ManagementStore(url,actor['center_id'])
    values=dict(name='Mistaken class',subject='French',level='Bac',bac_track='',exam_period='',max_enrollment='10',weekday='1',start_time='10:00',end_time='11:00',start_date='2026-12-01',end_date='2026-12-31')
    row,_=ClassStore(url,actor['center_id']).create_class(uuid4(),values)
    values.update(name='Corrected class',weekday='2')
    data.save_class(row['id'],values)
    assert data.record('classes',row['id'])['name']=='Corrected class'
    data.lifecycle('classes',row['id'],'archive')
    assert data.record('classes',row['id'])['archived_at'] is not None
    data.lifecycle('classes',row['id'],'restore')
    assert data.record('classes',row['id'])['archived_at'] is None
    data.lifecycle('classes',row['id'],'delete')
    assert data.record('classes',row['id']) is None


def test_linked_history_and_active_enrollment_cannot_be_deleted_or_archived(context):
    url,_,_,actor=context;data=ManagementStore(url,actor['center_id'])
    klass=identity(CENTERS[0],'class',0);family=identity(CENTERS[0],'family',0)
    for kind,key in [('classes',klass),('families',family)]:
        with pytest.raises(ValueError,match='enrollment'):data.lifecycle(kind,key,'archive')
    with pytest.raises(ValueError,match='history'):data.lifecycle('classes',klass,'delete')
    with pytest.raises(psycopg.IntegrityError):data.lifecycle('families',family,'delete')
    assert data.record('families',family) is not None


def test_only_mayas_explicit_grants_allow_center_switching(context):
    _,_,data,actor=context
    other=identity(CENTERS[1],'staff',0)
    assert {r['center_id'] for r in data.centers(actor)}==set(CENTERS)
    assert data.context(actor,other)['center_id']==CENTERS[1]
    restricted=dict(actor,id=identity(CENTERS[0],'staff',1),access_role='attendance_staff')
    with pytest.raises(PermissionError):data.context(restricted,other)
    with pytest.raises(PermissionError):data.context(actor,identity(CENTERS[0],'staff',3))


def test_setup_link_is_private_one_use_and_invalidates_existing_sessions(context):
    url,staff,data,actor=context
    name='test.'+uuid4().hex
    sid=staff.create_staff(actor,dict(full_name='Temporary Staff',email=name+'@demo.test',username=name,access_role='attendance_staff',password_hash=generate_password_hash('Unused-random-password!')))
    token=data.issue_setup(actor,'staff',sid,name)
    replacement=data.issue_setup(actor,'staff',sid,name)
    with pytest.raises(ValueError,match='invalid'):data.redeem(token,'New-private-password!')
    assert data.redeem(replacement,'New-private-password!')=='staff'
    with pytest.raises(ValueError,match='invalid'):data.redeem(replacement,'Another-password!')
    credential=staff.credential(name);assert check_password_hash(credential['password_hash'],'New-private-password!')
    session=secrets.token_urlsafe(32);assert staff.start_session(credential,session)
    person=staff.resolve(session)
    data.change_password('staff',person,'New-private-password!','Changed-private-password!')
    assert staff.resolve(session) is None
    assert check_password_hash(staff.credential(name)['password_hash'],'Changed-private-password!')


def test_student_edit_and_cross_center_denial(context):
    url,_,_,actor=context;data=ManagementStore(url,actor['center_id']);student=identity(CENTERS[0],'student',0)
    original=data.record('students',student)
    data.save_student(student,dict(first_name='Corrected',last_name='Demo',date_of_birth='2012-02-01'))
    assert data.record('students',student)['first_name']=='Corrected'
    data.save_student(student,dict(first_name=original['first_name'],last_name=original['last_name'],date_of_birth=''))
    with pytest.raises(LookupError):data.save_student(identity(CENTERS[1],'student',0),dict(first_name='Forged',last_name='Change'))


def test_last_owner_cannot_be_deactivated(context):
    _,_,data,actor=context
    actor=data.context(actor,identity(CENTERS[1],'staff',0))
    with pytest.raises(ValueError,match='Owner'):data.save_staff(actor,identity(CENTERS[1],'staff',0),dict(full_name='Maya Haddad',email='x@demo.test'))


def test_manager_routes_reject_restricted_staff_and_require_csrf():
    staff=MemoryStaff();app=create_app(dict(TESTING=True,AUTH_REPOSITORY=staff))
    for role in ['attendance','billing']:
        client=app.test_client();signin(client,role)
        for path in ['/manage/classes','/manage/families','/manage/students','/account/centers','/accounts/staff/new']:
            assert client.get(path).status_code==403
        assert client.post('/manage/classes/'+str(uuid4())+'/delete',data=dict(confirm='yes',csrf=csrf(client,'/workspace'))).status_code==403
    owner=app.test_client();signin(owner,'owner')
    assert owner.post('/account/centers',data=dict(staff_id=uuid4())).status_code==403
    assert owner.post('/manage/classes/'+str(uuid4())+'/delete',data=dict(confirm='yes')).status_code==403


def test_public_setup_does_not_grant_role_or_center_access():
    app=create_app(dict(TESTING=True));client=app.test_client()
    assert client.get('/account/setup?token='+secrets.token_urlsafe(32)).status_code==302
    assert client.get('/account/setup').status_code==200
    assert client.get('/workspace').status_code==302
    assert client.post('/account/setup',data=dict(password='Some-password!',confirm='Some-password!')).status_code==403


def test_bootstrap_demo_access_does_not_reset_edited_data(context,monkeypatch):
    from scripts.bootstrap_demo_access import main
    url,_,_,actor=context
    monkeypatch.setenv('DATABASE_URL',url)
    monkeypatch.setenv('TUTORDESK_OWNER_USERNAME','jounieh.staff1@demo.tutordesk.test')
    monkeypatch.delenv('IDENTITY_URL',raising=False);monkeypatch.delenv('ACADEMIC_URL',raising=False)
    main()
    from uuid import uuid5,NAMESPACE_URL
    family=uuid5(NAMESPACE_URL,'tutordesk-live-demo-family/'+str(actor['center_id']))
    with psycopg.connect(url) as conn:
        conn.execute("UPDATE families SET parent_name='Edited by the manager' WHERE id=%s",(family,))
    main()
    assert ManagementStore(url,actor['center_id']).record('families',family)['parent_name']=='Edited by the manager'


def test_release_migrations_have_unique_numbers():
    from scripts.db_migrate import migration_plan
    names=[p.name for p in migration_plan()]
    assert '031_management.sql' in names
    assert len(names)==len({name.split('_')[0] for name in names})


def test_new_center_creation_is_owned_and_idempotent(context):
    _,_,data,actor=context
    name='Owner-created center '+uuid4().hex
    target=data.create_center(actor,name)
    assert data.create_center(actor,name)==target
    assert data.context(actor,target)['center_name']==name
    restricted=dict(actor,id=identity(CENTERS[0],'staff',1),access_role='attendance_staff')
    with pytest.raises(PermissionError):data.create_center(restricted,'Forged center')


def test_owner_can_prepare_family_and_child_before_enrollment_without_duplicate_saves(context):
    url,_,_,actor=context;data=ManagementStore(url,actor['center_id'])
    family,child=uuid4(),uuid4()
    values=dict(parent_name='New Parent',phone='71123456',email='',preferred_language='fr')
    assert data.create_family(family,values)==family
    assert data.create_family(family,values)==family
    with pytest.raises(ValueError,match='already used'):data.create_family(family,dict(values,parent_name='Changed'))
    child_values=dict(first_name='New',last_name='Child',date_of_birth='2016-01-01')
    assert data.create_student(family,child,child_values)==child
    assert data.create_student(family,child,child_values)==child
    with pytest.raises(ValueError):data.create_student(family,uuid4(),dict(child_values,date_of_birth='2999-01-01'))
    other=ManagementStore(url,CENTERS[1])
    with pytest.raises(ValueError,match='active family'):other.create_student(family,uuid4(),child_values)
    data.lifecycle('families',family,'archive')
    with pytest.raises(ValueError,match='active family'):data.create_student(family,uuid4(),child_values)
    data.lifecycle('families',family,'restore')
    data.lifecycle('students',child,'delete');data.lifecycle('families',family,'delete')


def test_new_record_pages_require_owner_and_csrf_before_using_database():
    staff=MemoryStaff();app=create_app(dict(TESTING=True,AUTH_REPOSITORY=staff))
    for role in ('attendance','billing'):
        client=app.test_client();signin(client,role)
        assert client.get('/manage/families/new').status_code==403
        assert client.get('/manage/families/'+str(uuid4())+'/students/new').status_code==403
    client=app.test_client();signin(client,'owner')
    assert client.get('/manage/families/new').status_code==200
    assert client.post('/manage/families/new',data={'parent_name':'Forged'}).status_code==403
    assert client.get('/account/access').status_code==200
    assert b'Manage staff' in client.get('/account/access').data


def test_existing_child_enrollment_preserves_family_student_and_submission(context):
    from datetime import datetime,timedelta,timezone
    url,_,_,actor=context;data=ManagementStore(url,actor['center_id'])
    family,child,klass,lesson,submission=[uuid4() for _ in range(5)]
    data.create_family(family,dict(parent_name='Existing Parent',phone='71123456',preferred_language='en'))
    data.create_student(family,child,dict(first_name='Existing',last_name='Child'))
    with psycopg.connect(url) as conn:
        conn.execute("INSERT INTO classes(id,center_id,name,max_enrollment,weekday,start_time,end_time,start_date) VALUES(%s,%s,'Existing child class',1,1,'10:00','11:00','2026-01-01')",(klass,actor['center_id']))
        starts=datetime.now(timezone.utc)+timedelta(days=2)
        conn.execute('INSERT INTO class_occurrences(id,center_id,class_id,starts_at,ends_at) VALUES(%s,%s,%s,%s,%s)',(lesson,actor['center_id'],klass,starts,starts+timedelta(hours=1)))
        before=conn.execute('SELECT (SELECT count(*) FROM families),(SELECT count(*) FROM students)').fetchone()
    values=dict(submission_id=str(submission),occurrence_id=str(lesson),tuition_amount='100',currency='USD',language='en')
    enrollment=data.enroll_existing(child,values)
    assert data.enroll_existing(child,values)==enrollment
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT (SELECT count(*) FROM families),(SELECT count(*) FROM students)').fetchone()==before
        assert conn.execute('SELECT student_id FROM enrollments WHERE id=%s',(enrollment,)).fetchone()[0]==child
    with pytest.raises(ValueError):ManagementStore(url,CENTERS[1]).enroll_existing(child,dict(values,submission_id=str(uuid4())))


def test_existing_enrollment_async_response_uses_saved_recovery_contract():
    staff=MemoryStaff();student,family,enrollment=uuid4(),uuid4(),uuid4()
    class Records:
        def record(self,kind,key):
            if kind=='students':return dict(id=student,family_id=family,first_name='Lina',last_name='Saad')
            return dict(id=family,parent_name='Nadine',preferred_language='en')
        def enroll_existing(self,key,values):
            assert key==student
            if values.get('tuition_amount')=='bad':raise ValueError('Check tuition')
            return enrollment
    class Center:
        def availability(self):return []
    app=create_app(dict(TESTING=True,AUTH_REPOSITORY=staff,MANAGEMENT_STORE_FACTORY=lambda *_:Records(),CENTER_REPOSITORY_FACTORY=lambda *_:Center()))
    client=app.test_client();signin(client,'owner');path='/manage/students/'+str(student)+'/enroll'
    response=client.post(path,data=dict(csrf=csrf(client,path),tuition_amount='100'),headers={'X-TD17-Async':'1'})
    assert response.status_code==200 and response.json==dict(state='saved',url='/enrollments/'+str(enrollment))
    response=client.post(path,data=dict(csrf=csrf(client,path),tuition_amount='bad'),headers={'X-TD17-Async':'1'})
    assert response.status_code==422 and response.json['state']=='rejected'


def test_enable_parent_without_account_explains_setup_instead_of_server_error():
    staff=MemoryStaff();family=uuid4()
    class Families:
        def family_profile(self,key):return {'family':dict(id=key,parent_name='Nadine'),'children':[]}
    class Records:
        def record(self,*_):return {'archived_at':None}
    class Accounts:
        def family_access(self,*_):raise ValueError('Issue a setup link so the family can create its password first.')
    app=create_app(dict(TESTING=True,AUTH_REPOSITORY=staff,ACCOUNT_STORE=Accounts(),FAMILY_STORE_FACTORY=lambda *_:Families(),MANAGEMENT_STORE_FACTORY=lambda *_:Records()))
    client=app.test_client();signin(client,'owner')
    response=client.post('/accounts/family/'+str(family)+'/access',data=dict(csrf=csrf(client,'/workspace'),active='1'))
    assert response.status_code==302 and response.location.endswith('/families/'+str(family))
    page=client.get('/workspace').get_data(as_text=True)
    assert 'Issue a setup link' in page and 'role="alert"' in page
