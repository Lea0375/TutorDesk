"""How the website talks to the Billing service (services/billing).

The website is the only part the browser sees. For each page it asks Billing
over HTTP, as the signed-in staff member: it signs a short-lived token
(HS256, shared TUTORDESK_JWT_SECRET) carrying that person's center and role.
The center always comes from the server-side session (TD-5), never the browser.

Settings (environment variables):
  BILLING_URL           e.g. https://tutordesk-billing.onrender.com
  TUTORDESK_JWT_SECRET  the same secret the Billing service uses (32+ characters)

If Billing is not configured, unreachable, slow or answers with an error, the
caller gets BillingUnavailable and shows an "unavailable" page: never old figures.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from flask import current_app

TIMEOUT_SECONDS = 5
TOKEN_SECONDS = 60
READ_TIMEOUT_SECONDS = 8
log = logging.getLogger(__name__)
# Website roles (TD-4) -> Billing service roles. Anything else gets no Billing access.
ROLE_MAP = {'owner_manager': 'manager', 'billing_staff': 'billing', 'attendance_staff': 'attendance'}


class BillingUnavailable(OSError):
    """Billing could not answer. The message is for logs only, never for the page.
    An OSError, like a lost database connection, so pages that already show
    "unavailable" on connection problems (TD-21's statement, TC-6.4) do so here too."""


class BillingNotFound(Exception):
    pass


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def service_token(staff, secret, now=None):
    """A signed token for one request, valid for 60 seconds."""
    now = int(now if now is not None else time.time())
    header = {'alg': 'HS256', 'typ': 'JWT'}
    claims = {'sub': str(staff['id']), 'center_id': str(staff['center_id']),
              'role': ROLE_MAP.get(staff.get('access_role'), 'none'),
              'iss': 'tutordesk-web', 'iat': now, 'exp': now + TOKEN_SECONDS}
    signing_input = _b64(json.dumps(header, separators=(',', ':')).encode()) + '.' + \
        _b64(json.dumps(claims, separators=(',', ':')).encode())
    signature = hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest()
    return signing_input + '.' + _b64(signature)


def _http_get(url, headers, method='GET', body=None):
    """Default transport: (status, parsed JSON). Tests replace it with BILLING_TRANSPORT."""
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers = dict(headers, **{'Content-Type': 'application/json'})
    try:
        with urlopen(Request(url, data=data, headers=headers, method=method), timeout=(READ_TIMEOUT_SECONDS if method=='GET' else TIMEOUT_SECONDS)) as response:
            return response.status, json.loads(response.read() or b'null')
    except HTTPError as error:
        try:
            body = json.loads(error.read() or b'null')
        except ValueError:
            body = None
        return error.code, body


def billing_configured():
    """True when this website should take money data from the Billing service (BILLING_URL is set)."""
    return bool(current_app.config.get('BILLING_URL') or os.getenv('BILLING_URL', '').strip())


def billing_get(staff, path, params=None):
    """GET a Billing endpoint as this staff member and return its JSON."""
    base = (current_app.config.get('BILLING_URL') or os.getenv('BILLING_URL', '')).rstrip('/')
    secret = current_app.config.get('BILLING_JWT_SECRET') or os.getenv('TUTORDESK_JWT_SECRET', '')
    if not base or len(secret) < 32:
        raise BillingUnavailable('BILLING_URL or TUTORDESK_JWT_SECRET is not configured')
    query = ('?' + urlencode({k: v for k, v in (params or {}).items() if v is not None})) if params else ''
    transport = current_app.config.get('BILLING_TRANSPORT', _http_get)
    last_kind = 'unavailable'
    for attempt in range(2):
        # Fresh token for each bounded, read-only attempt. Never retry a payment
        # or plan write here, and never return cached financial figures.
        headers = {'Authorization': 'Bearer ' + service_token(staff, secret), 'Accept': 'application/json'}
        try:
            status, body = transport(base + path + query, headers)
        except (URLError, OSError, ValueError) as error:
            last_kind = type(error).__name__
        else:
            if status == 404:
                raise BillingNotFound(path)
            if status == 200 and isinstance(body, dict):
                return body
            last_kind = 'HTTP ' + str(status)
            if status not in (200, 500, 502, 503, 504):
                # Invalid authentication, permissions or other permanent errors
                # need configuration correction, not repeated requests.
                break
        if attempt == 0:
            continue
    log.warning('Billing read unavailable (%s); route=%s', last_kind, path)
    raise BillingUnavailable('Billing read failed: ' + last_kind)


def family_path(family_id, suffix):
    return f'/families/{quote(str(family_id))}/{suffix}'


def billing_post(staff, path, body):
    """POST to Billing as this staff member. Returns (status, JSON) for 2xx and 4xx validation answers
    (the caller shows them); raises BillingUnavailable when Billing cannot answer properly."""
    base = (current_app.config.get('BILLING_URL') or os.getenv('BILLING_URL', '')).rstrip('/')
    secret = current_app.config.get('BILLING_JWT_SECRET') or os.getenv('TUTORDESK_JWT_SECRET', '')
    if not base or len(secret) < 32:
        raise BillingUnavailable('BILLING_URL or TUTORDESK_JWT_SECRET is not configured')
    headers = {'Authorization': 'Bearer ' + service_token(staff, secret), 'Accept': 'application/json'}
    transport = current_app.config.get('BILLING_TRANSPORT', _http_get)
    try:
        status, answer = transport(base + path, headers, 'POST', body)
    except (URLError, OSError, ValueError) as error:
        raise BillingUnavailable(f'Billing request failed: {type(error).__name__}') from None
    if status in (200, 201, 409, 422) and isinstance(answer, dict):
        return status, answer
    raise BillingUnavailable(f'Billing answered {status}')
