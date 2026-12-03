from unittest.mock import patch
from tutordesk_app import create_app


def test_maintenance_blocks_writes_before_authentication_or_database_access():
    app=create_app({'TESTING':True,'MAINTENANCE_MODE':True,'DATABASE_URL':'not-used'})
    client=app.test_client()
    with client.session_transaction() as session:session['auth_token']='existing-session'
    with patch('psycopg.connect',side_effect=AssertionError('A write reached database/authentication')):
        for path in ('/login','/enrollment','/family/login','/staff'):
            response=client.post(path,data={})
            assert response.status_code==503
            assert response.headers['Retry-After']=='60'
    assert app.test_client().get('/health/live').status_code==200


def test_maintenance_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv('TUTORDESK_MAINTENANCE',raising=False)
    app=create_app({'TESTING':True})
    assert not app.config['MAINTENANCE_MODE']
    assert app.test_client().get('/login').status_code==200
