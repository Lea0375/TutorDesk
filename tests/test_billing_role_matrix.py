"""TD-22: every deployed Billing API operation denies attendance and parent tokens."""
import importlib.util
from pathlib import Path
import sys,time
from uuid import uuid4
import jwt
import pytest


@pytest.mark.parametrize('role',['attendance','family'])
def test_all_billing_routes_reject_non_billing_roles_without_database(role):
    package='td_billing_security_test'
    root=Path(__file__).resolve().parents[1]/'services/billing/app'
    spec=importlib.util.spec_from_file_location(package,root/'__init__.py',submodule_search_locations=[str(root)])
    module=importlib.util.module_from_spec(spec);sys.modules[package]=module;spec.loader.exec_module(module)
    secret='unit-only-billing-secret-at-least-32-characters'
    app=module.create_app(database_url='postgresql://invalid-do-not-connect',jwt_secret=secret)
    client=app.test_client()
    token=jwt.encode(dict(sub='test-account',center_id=str(uuid4()),role=role,exp=int(time.time())+60),secret,algorithm='HS256')
    for rule in app.url_map.iter_rules():
        if rule.rule.startswith('/health/') or rule.endpoint=='static':continue
        path=rule.build({a:str(uuid4()) for a in rule.arguments})[1]
        for method in rule.methods-{'HEAD','OPTIONS'}:
            response=client.open(path,method=method,json={},headers={'Authorization':'Bearer '+token})
            assert response.status_code==403,(rule,method,role,response.status_code)
