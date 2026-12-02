"""How the website talks to the Documents service (services/documents), which owns
the parent notice log (TD-29). Same pattern as billing_client.py: each request is
signed as the signed-in staff member with a 60-second token (shared
TUTORDESK_JWT_SECRET); the center always comes from the server-side session.

Settings (environment variables):
  DOCUMENTS_URL         e.g. https://tutordesk-documents.onrender.com
  TUTORDESK_JWT_SECRET  the same secret the services use (32+ characters)

If Documents cannot answer, BillingUnavailable is raised (an OSError), so the page
shows "unavailable", never old data. Tests replace the network with DOCUMENTS_TRANSPORT.
"""
import os
from urllib.error import URLError

from flask import current_app

from .billing_client import BillingNotFound, BillingUnavailable, _http_get, service_token


def documents_configured():
    """True when notices are kept by the Documents service (DOCUMENTS_URL is set)."""
    return bool(current_app.config.get('DOCUMENTS_URL') or os.getenv('DOCUMENTS_URL', '').strip())


def _send(staff, path, method='GET', body=None):
    base = (current_app.config.get('DOCUMENTS_URL') or os.getenv('DOCUMENTS_URL', '')).rstrip('/')
    secret = current_app.config.get('BILLING_JWT_SECRET') or os.getenv('TUTORDESK_JWT_SECRET', '')
    if not base or len(secret) < 32:
        raise BillingUnavailable('DOCUMENTS_URL or TUTORDESK_JWT_SECRET is not configured')
    headers = {'Authorization': 'Bearer ' + service_token(staff, secret), 'Accept': 'application/json'}
    transport = current_app.config.get('DOCUMENTS_TRANSPORT', _http_get)
    try:
        status, answer = transport(base + path, headers, method, body)
    except (URLError, OSError, ValueError) as error:
        raise BillingUnavailable(f'Documents request failed: {type(error).__name__}') from None
    if status == 404:
        raise BillingNotFound(path)
    if status in (200, 201) and isinstance(answer, dict):
        return answer
    raise BillingUnavailable(f'Documents answered {status}')


def documents_get(staff, path):
    return _send(staff, path)


def documents_post(staff, path, body=None):
    return _send(staff, path, 'POST', body if body is not None else {})
