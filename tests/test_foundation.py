from unittest.mock import MagicMock, patch
import psycopg
from tutordesk_app import create_app


def test_home_and_liveness_without_database():
    app=create_app({'TESTING':True,'DATABASE_URL':''})
    client=app.test_client()
    assert client.get('/').status_code==200
    assert b'TutorDesk' in client.get('/').data
    assert client.get('/health/live').json=={'status':'ok'}
    assert client.get('/health/ready').status_code==503


def test_ready_checks_schema():
    app=create_app({'TESTING':True,'DATABASE_URL':'test-only'})
    conn=MagicMock()
    conn.execute.return_value.fetchone.return_value=(True,)
    with patch('tutordesk_app.psycopg.connect') as connect:
        connect.return_value.__enter__.return_value=conn
        assert app.test_client().get('/health/ready').json=={'status':'ready'}
        connect.assert_called_once_with('test-only',connect_timeout=5)


def test_uninitialized_database_is_not_ready():
    app=create_app({'TESTING':True,'DATABASE_URL':'test-only'})
    with patch('tutordesk_app.psycopg.connect') as connect:
        connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value=(False,)
        assert app.test_client().get('/health/ready').status_code==503


def test_database_failure_does_not_expose_credentials():
    app=create_app({'TESTING':True,'DATABASE_URL':'postgresql://private-password'})
    with patch('tutordesk_app.psycopg.connect',side_effect=psycopg.OperationalError('private-password')):
        response=app.test_client().get('/health/ready')
    assert response.status_code==503
    assert b'private-password' not in response.data


def test_unknown_routes_are_not_fake_features():
    assert create_app({'TESTING':True}).test_client().get('/not-built').status_code==404
