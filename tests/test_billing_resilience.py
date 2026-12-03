"""Bounded retries apply to reads only, with fresh tokens and no stale figures."""
from unittest.mock import Mock
import pytest
from tutordesk_app import create_app
from tutordesk_app.billing_client import billing_get,billing_post,BillingUnavailable,BillingNotFound
from test_auth import MemoryStaff

def run(transport):
    return create_app(dict(TESTING=True,BILLING_URL='https://billing.test',BILLING_JWT_SECRET='private-test-secret-at-least-32-characters',BILLING_TRANSPORT=transport))

@pytest.mark.parametrize('failure',[TimeoutError('timed out'),(503,None),(502,{'error':'starting'}),(200,None)])
def test_transient_read_failure_recovers_with_a_fresh_response(failure):
    fn=Mock(side_effect=[failure,(200,{'families':[]})]);app=run(fn)
    with app.app_context():assert billing_get(MemoryStaff().owner,'/family-balances')=={'families':[]}
    assert fn.call_count==2

def test_permanent_auth_error_is_not_retried():
    fn=Mock(return_value=(401,{'error':'unauthorized'}));app=run(fn)
    with app.app_context(),pytest.raises(BillingUnavailable):billing_get(MemoryStaff().owner,'/family-balances')
    assert fn.call_count==1

def test_outage_is_bounded_and_does_not_return_old_data():
    fn=Mock(side_effect=TimeoutError('timed out'));app=run(fn)
    with app.app_context(),pytest.raises(BillingUnavailable):billing_get(MemoryStaff().owner,'/family-balances')
    assert fn.call_count==2

def test_payment_write_is_never_retried():
    fn=Mock(side_effect=TimeoutError('timed out'));app=run(fn)
    with app.app_context(),pytest.raises(BillingUnavailable):billing_post(MemoryStaff().owner,'/payments',{'amount':'10'})
    assert fn.call_count==1


def test_workspace_does_not_advertise_presentation_accounts():
    from test_auth import signin
    staff=MemoryStaff();app=create_app(dict(TESTING=True,AUTH_REPOSITORY=staff));client=app.test_client()
    signin(client,'owner')
    page=client.get('/workspace').get_data(as_text=True)
    assert 'Demo accounts' not in page and 'Manage your center' not in page
    assert 'href="/classes"' in page and 'href="/staff"' in page
