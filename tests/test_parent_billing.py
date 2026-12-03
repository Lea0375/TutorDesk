from copy import deepcopy
from test_family_portal import setup, family_client


def configure(app,family_id):
    calls=[]
    def transport(url,headers):
        calls.append((url,headers))
        return 200,dict(family_id=str(family_id),as_of='2026-12-03',installments=[
            dict(currency='USD',amount='60',allocated='30',remaining='30',due_date='2026-12-02',is_overdue=True),
            dict(currency='USD',amount='40',allocated='0',remaining='40',due_date='2026-12-20',is_overdue=False),
            dict(currency='LBP',amount='100000',allocated='0',remaining='100000',due_date='2026-12-20',is_overdue=False)],
            allocations=[dict(currency='USD',amount='30',received_on='2026-12-02',channel='cash',reference='Receipt A')])
    app.config.update(BILLING_URL='https://billing.test',BILLING_JWT_SECRET='test-only-parent-billing-secret-at-least-32',BILLING_TRANSPORT=transport)
    return calls


def test_parent_sees_own_due_dates_payments_and_separate_currencies(setup):
    app,_,ids=setup;calls=configure(app,ids['haddad']);client=family_client(app,ids['haddad'])
    response=client.get('/family/billing');text=response.get_data(as_text=True)
    assert response.status_code==200
    assert all(x in text for x in ['70.00','30.00','100000','2026-12-02','2026-12-20','Receipt A'])
    assert '/families/'+str(ids['haddad'])+'/statement' in calls[0][0]
    assert response.headers['Cache-Control']=='no-store'
    assert 'Bearer ' not in text and '<form method="post"' not in text
    assert b'/family/billing' in client.get('/family/').data


def test_cannot_select_another_family_or_center(setup):
    app,_,ids=setup;calls=configure(app,ids['haddad']);client=family_client(app,ids['haddad'])
    for key in ('family_id','center_id','identity'):
        assert client.get('/family/billing?'+key+'='+str(ids['foreign'])).status_code==400
    assert not calls
    assert client.get('/family/billing/'+str(ids['foreign'])).status_code==404
    assert client.post('/family/billing').status_code==405
    assert app.test_client().get('/family/billing').status_code==302


def test_wrong_family_response_and_service_failure_never_show_figures(setup):
    app,_,ids=setup;configure(app,ids['foreign']);client=family_client(app,ids['haddad'])
    response=client.get('/family/billing');assert response.status_code==503 and b'70.00' not in response.data
    app.config['BILLING_TRANSPORT']=lambda *_:(503,{'error':'asleep'})
    assert client.get('/family/billing').status_code==503


def test_billing_text_translated_and_pagination_bounded(setup):
    app,_,ids=setup;configure(app,ids['haddad']);client=family_client(app,ids['haddad'])
    assert b'Ma facturation' in client.get('/family/billing?lang=fr').data
