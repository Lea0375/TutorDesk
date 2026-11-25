from uuid import uuid4
import pytest
from tutordesk_app import create_app
from test_auth import MemoryStaff, signin
from test_center_scope import center_setup


@pytest.fixture
def recovery_app():
    staff = MemoryStaff()
    state = dict(state='saved',record_id=uuid4())
    calls = []
    class Bound:
        def __init__(self,url,center): calls.append(center)
        def reconcile(self,kind,submission): return state.copy()
    app = create_app(dict(TESTING=True, AUTH_REPOSITORY=staff, RECOVERY_STORE_FACTORY=Bound))
    return app,staff,state,calls


@pytest.mark.parametrize('kind', ['class','enrollment'])
@pytest.mark.parametrize('status', ['saved','retry','unconfirmed'])
def test_reconciliation_reports_only_confirmed_results(recovery_app,kind,status):
    app,staff,state,calls = recovery_app
    state['state'] = status
    client = app.test_client()
    signin(client,'owner')
    response = client.get(f'/api/submissions/{kind}/{uuid4()}')
    assert response.status_code == 200
    assert response.json['state'] == status
    assert response.json['retry_allowed'] is (status=='retry')
    assert bool(response.json['url']) is (status=='saved')
    assert calls == [staff.center]
    assert response.headers['Cache-Control'] == 'no-store'


def test_reconciliation_permissions_and_center_claim(recovery_app):
    app,_,_,_ = recovery_app
    path=f'/api/submissions/class/{uuid4()}'
    client=app.test_client()
    assert client.get(path).status_code==401
    signin(client,'attendance')
    assert client.get(path).status_code==403
    assert client.get(f'/api/submissions/enrollment/{uuid4()}').status_code==200
    assert client.get(f'/api/submissions/enrollment/{uuid4()}?center_id={uuid4()}').status_code==400
    assert client.get(f'/api/submissions/payments/{uuid4()}').status_code==404


def test_enrollment_form_has_scoped_recovery_and_stable_submission(center_setup):
    from test_auth import csrf
    app,_,data=center_setup
    client=app.test_client()
    signin(client,'owner')
    page=client.get('/enrollment')
    assert b'data-save-kind="enrollment"' in page.data
    submission=page.data.split(b'name="submission_id" value="')[1].split(b'"')[0].decode()
    fields=dict(submission_id=submission,csrf=csrf(client,'/enrollment'),first_name='Karim',last_name='Test',
                parent_name='Maya',phone='71111111',email='',currency='USD',tuition_amount='100',language='en',
                occurrence_id=str(data.identity('occurrences',data.a)))
    result=client.post('/enrollment',data=fields,headers={'X-TD17-Async':'1'})
    assert result.json['state']=='saved' and result.json['url'].startswith('/enrollments/')
    fields['phone']=''
    result=client.post('/enrollment',data=fields,headers={'X-TD17-Async':'1'})
    assert result.status_code==422 and result.json['state']=='rejected'
    assert 'Parent contact' in result.json['error']
