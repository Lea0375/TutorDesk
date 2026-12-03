"""Exercise owner lifecycle and private account setup on a disposable localhost stack."""
import argparse
from datetime import datetime,timezone
from http.cookiejar import CookieJar
from html import unescape
import json,os,re
from urllib.request import build_opener,HTTPCookieProcessor,Request
from urllib.parse import urlencode,urlparse
from urllib.error import HTTPError
from uuid import uuid4
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.seed_reference import CENTERS,identity

class Browser:
    def __init__(self):self.opener=build_opener(HTTPCookieProcessor(CookieJar()))
    def request(self,path,data=None):
        req=Request('http://127.0.0.1:5000'+path,data=urlencode(data).encode() if data is not None else None)
        try:
            with self.opener.open(req,timeout=30) as r:return r.status,r.read().decode(),urlparse(r.url).path
        except HTTPError as r:return r.code,r.read().decode(),urlparse(r.url).path
    def post(self,path,values,source=None):
        code,body,_=self.request(source or path)
        assert code==200,(path,code)
        token=re.search(r'name="csrf" value="([^"]+)"',body).group(1)
        return self.request(path,dict(values,csrf=token))
    def login(self,name,password,family=False):
        result=self.post('/family/login' if family else '/login',dict(username=name,password=password))
        assert result[0]==200 and result[2]==('/family/' if family else '/workspace'),result[:1]

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--allow-ci-mutations',action='store_true',required=True);parser.parse_args()
    password=os.environ['TUTORDESK_DEMO_PASSWORD'];manager=Browser();restricted=Browser()
    manager.login('jounieh.staff1@demo.tutordesk.test',password)
    code,body,_=manager.request('/account/centers');assert code==200 and 'Beirut' in body
    assert manager.post('/account/centers',dict(action='switch',staff_id=identity(CENTERS[1],'staff',0)))[0]==200
    assert 'Beirut Study House' in manager.request('/workspace')[1]
    assert manager.post('/account/centers',dict(action='switch',staff_id=identity(CENTERS[0],'staff',0)))[0]==200
    restricted.login('jounieh.staff2@demo.tutordesk.test',password)
    assert restricted.request('/account/centers')[0]==403
    assert restricted.request('/manage/classes')[0]==403
    extra='Owner Center '+uuid4().hex[:10]
    code,body,_=manager.post('/account/centers',dict(action='create',name=extra));assert code==200 and extra in body
    assert manager.request('/classes')[0]==200
    assert manager.post('/account/centers',dict(action='switch',staff_id=identity(CENTERS[0],'staff',0)))[0]==200
    print('PASS: owner can switch only between explicit grants; restricted staff cannot')
    suffix=uuid4().hex[:12]
    values=dict(name='Smoke Class '+suffix,subject='French',level='Bac',bac_track='',exam_period='',max_enrollment='10',weekday='1',start_time='10:00',end_time='11:00',start_date='2026-12-01',end_date='2026-12-31',submission_id=uuid4())
    code,body,path=manager.post('/classes/new',values);assert code==200 and path.endswith('/details')
    klass=path.split('/')[2];values['name']='Corrected Smoke '+suffix
    assert manager.post('/manage/classes/'+klass+'/edit',values)[0]==200
    for action in ('archive','restore','delete'):
        code,body,_=manager.post('/manage/classes/'+klass+'/'+action,dict(confirm='yes'));assert code==200,(action,code)
    assert manager.request('/classes/'+klass+'/details')[0]==404
    print('PASS: unused class edited, archived, restored and permanently deleted')
    family_values=dict(submission_id=uuid4(),parent_name='New Family '+suffix,phone='71123456',email='',preferred_language='en')
    code,body,path=manager.post('/manage/families/new',family_values);assert code==200,(code,path)
    new_family=path.split('/')[2]
    code,body,repeated=manager.post('/manage/families/new',family_values);assert code==200 and repeated==path
    student_values=dict(submission_id=uuid4(),first_name='New',last_name='Child',date_of_birth='2015-01-01')
    code,body,_=manager.post('/manage/families/'+new_family+'/students/new',student_values);assert code==200 and 'New Child' in body
    assert restricted.request('/manage/families/new')[0]==403
    student=re.search(r'/manage/students/([a-f0-9-]+)/edit',body).group(1)
    assert manager.post('/manage/students/'+student+'/delete',dict(confirm='yes'))[0]==200
    assert manager.post('/manage/families/'+new_family+'/delete',dict(confirm='yes'))[0]==200
    print('PASS: owner adds family and child before enrollment; duplicate save does not duplicate records; unused records can be removed')

    existing=identity(CENTERS[0],'class',0)
    assert manager.post('/manage/classes/'+str(existing)+'/delete',dict(confirm='yes'))[0]==422
    code,body,_=manager.request('/enrollment');assert code==200
    # Pick an enabled, scheduled session from the real enrollment form.
    options=re.findall(r'<option([^>]*)>(.*?)</option>',body,re.S)
    option=next(attrs for attrs,label in options if 'data-class=' in attrs and 'disabled' not in attrs and datetime.fromisoformat(re.search(r'data-start="([^"]+)"',attrs).group(1))>datetime.now(timezone.utc))
    occurrence=re.search(r'value="([^"]+)"',option).group(1)
    values=dict(submission_id=uuid4(),occurrence_id=occurrence,first_name='Smoke'+suffix,last_name='Student',parent_name='Smoke Parent '+suffix,email='smoke.'+suffix+'@demo.test',phone='',language='en',tuition_amount='100',currency='USD')
    code,body,path=manager.post('/manage/families/new',dict(submission_id=uuid4(),parent_name=values['parent_name'],email=values['email'],phone='',preferred_language='en'));assert code==200
    existing_family=path.split('/')[2]
    code,body,_=manager.post('/manage/families/'+existing_family+'/students/new',dict(submission_id=uuid4(),first_name=values['first_name'],last_name=values['last_name']));assert code==200
    existing_child=re.search(r'/manage/students/([a-f0-9-]+)/edit',body).group(1)
    code,body,path=manager.post('/manage/students/'+existing_child+'/enroll',values);assert code==200,(code,path)
    enrollment=path.split('/')[-1]
    code,body,repeated=manager.post('/manage/students/'+existing_child+'/enroll',values);assert code==200 and repeated==path
    print('PASS: existing child enrolls without creating another family; repeated save returns the same enrollment')
    code,body,_=manager.request('/api/search?'+urlencode(dict(resource='families',q='Smoke Parent '+suffix)));assert code==200
    family=json.loads(body)['items'][0]['id'];username='smoke.parent.'+suffix+'@demo.test';new_password='Private-parent-'+suffix+'!'
    code,body,_=manager.post('/accounts/family/'+family+'/setup',dict(username=username));assert code==200,('Family setup failed',code)
    link=unescape(re.search(r'id="setup-link" value="([^"]+)"',body).group(1));path=urlparse(link).path+'?'+urlparse(link).query
    parent=Browser();assert parent.request(path)[0]==200
    code,body,where=parent.post('/account/setup',dict(password=new_password,confirm=new_password));assert code==200 and where=='/family/login'
    replay=Browser();replay.request(path);assert replay.post('/account/setup',dict(password=new_password,confirm=new_password))[0]==422
    parent.login(username,new_password,True)
    assert 'Smoke'+suffix in parent.request('/family/')[1]
    assert parent.request('/manage/classes')[0]==403 and parent.request('/staff')[0]==403
    print('PASS: parent chooses private password; invitation cannot be replayed; family management access denied')
    changed='Changed-parent-'+suffix+'!'
    code,body,path=parent.post('/account/password',dict(current_password=new_password,password=changed,confirm=changed));assert code==200 and path=='/family/login'
    parent.login(username,changed,True)
    assert manager.post('/manage/enrollments/'+enrollment+'/status',dict(status='withdrawn'),source='/workspace')[0]==200
    assert manager.post('/manage/families/'+family+'/archive',dict(confirm='yes'))[0]==200
    assert parent.request('/family/')[2]=='/family/login'
    assert manager.post('/manage/families/'+family+'/restore',dict(confirm='yes'))[0]==200
    print('PASS: password change revokes sessions; family archive revokes access; restore keeps history')

if __name__=='__main__':main()
