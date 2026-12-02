"""TD-27: Restart persistence test (NF-2, TN-2).

Given confirmed enrollment, attendance and payment records, when the app services
restart and the records are reopened, every field must match its pre-restart value.

What it does, against the stack in compose.restart.yaml:
  1. Saves the records the way the app does:
       enrollment  through the website's Enrollment form (signed in as the manager)
       attendance  a Present mark for that lesson (no attendance screen yet, so in the database)
       payment     through the Billing service: plan with 2 installments, then a USD 100.00
                   OMT payment split over both installments
  2. Reads everything back: every column of every row involved (website and Billing
     tables), plus what the app shows (enrollment receipt page, Billing payment receipt,
     tuition plan, family balance).
  3. Restarts the services, then reads everything again and compares field by field:
       round 1: the website and Billing services restart (the acceptance criterion)
       round 2: everything stops, database included, and starts again
  Exit code 0 = every field matched after every restart. Anything else = failed.

Run from the project folder:
  docker compose -f compose.restart.yaml up -d --build
  python scripts/restart_check.py
  docker compose -f compose.restart.yaml down -v
"""
import argparse
import base64
from datetime import date, datetime, timedelta
import hashlib
import hmac
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener
import uuid
from zoneinfo import ZoneInfo

import psycopg

COMPOSE = ['docker', 'compose', '-f', str(Path(__file__).resolve().parents[1] / 'compose.restart.yaml')]
DEFAULT_ROUNDS = [
    ('website and Billing services restart', [COMPOSE + ['restart', 'web', 'billing']]),
    ('everything stops and starts, database included', [COMPOSE + ['stop'], COMPOSE + ['up', '-d']]),
]
SETTINGS = dict(
    WEB_URL='http://127.0.0.1:5041', BILLING_URL='http://127.0.0.1:8041',
    DATABASE_URL='postgresql://tutordesk:restart_check_pw@127.0.0.1:5441/tutordesk',
    OWNER_USERNAME='restartcheck', OWNER_PASSWORD='restart-check-password',
    JWT_SECRET='restart-check-jwt-secret-0123456789abcdef')
TABLES = [  # (label, table, which id) - every column of each row is compared
    ('family', 'public.families', 'family'), ('student', 'public.students', 'student'),
    ('enrollment', 'public.enrollments', 'enrollment'), ('attendance', 'public.attendance', 'attendance'),
    ('billing enrollment', 'billing.billing_enrollments', 'enrollment'),
    ('tuition plan', 'billing.tuition_plans', 'plan'), ('installments', 'billing.installments', 'plan'),
    ('payment', 'billing.payments', 'payment'), ('payment allocations', 'billing.payment_allocations', 'payment'),
]
WHERE = {'billing.installments': 'tuition_plan_id', 'billing.payment_allocations': 'payment_id'}


def setting(name):
    return os.getenv('RESTART_CHECK_' + name) or SETTINGS[name]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Website:
    """A browser-like client for the website: keeps the session cookie, sends the form token."""

    def __init__(self, base):
        self.base, self.cookies = base.rstrip('/'), CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookies), NoRedirect)

    def request(self, path, form=None):
        data = urlencode(form).encode() if form is not None else None
        try:
            with self.opener.open(Request(self.base + path, data=data), timeout=20) as r:
                return r.status, r.headers, r.read().decode()
        except HTTPError as e:
            return e.code, e.headers, e.read().decode(errors='replace')

    def csrf(self, path):
        status, _, page = self.request(path)
        found = re.search(r'name="csrf" value="([^"]+)"', page)
        if not found:
            raise SystemExit(f'No form token on {path} (status {status}). Is the website running?')
        return found.group(1)

    def sign_in(self):
        status, headers, _ = self.request('/login', dict(csrf=self.csrf('/login'), username=setting('OWNER_USERNAME'),
                                                       password=setting('OWNER_PASSWORD')))
        if status not in (302, 303):
            raise SystemExit(f'Could not sign in as {setting("OWNER_USERNAME")} (status {status}).')


def token(staff_id, center_id):
    """A 10-minute Billing token for the manager (HS256, same secret as the services)."""
    def b64(data):
        return base64.urlsafe_b64encode(data).rstrip(b'=').decode()
    now = int(time.time())
    head = b64(json.dumps({'alg': 'HS256', 'typ': 'JWT'}).encode())
    body = b64(json.dumps({'sub': str(staff_id), 'center_id': str(center_id), 'role': 'manager',
                           'iat': now, 'exp': now + 600}).encode())
    sig = hmac.new(setting('JWT_SECRET').encode(), f'{head}.{body}'.encode(), hashlib.sha256).digest()
    return f'{head}.{body}.{b64(sig)}'


def billing(ids, path, body=None):
    request = Request(setting('BILLING_URL').rstrip('/') + path, method='POST' if body is not None else 'GET',
                      data=json.dumps(body).encode() if body is not None else None,
                      headers={'Authorization': 'Bearer ' + token(ids['staff'], ids['center']),
                               'Content-Type': 'application/json'})
    try:
        with build_opener().open(request, timeout=20) as r:
            return r.status, json.loads(r.read())
    except HTTPError as e:
        return e.code, json.loads(e.read() or b'null')


def wait_until_ready(seconds=120):
    """Both services answer /health/ready (the services sleep or restart: give them time)."""
    deadline = time.time() + seconds
    for url in (setting('WEB_URL'), setting('BILLING_URL')):
        while True:
            try:
                with build_opener().open(url.rstrip('/') + '/health/ready', timeout=5) as r:
                    if r.status == 200:
                        break
            except (HTTPError, URLError, OSError):
                pass
            if time.time() > deadline:
                raise SystemExit(f'{url} did not become ready in {seconds} seconds.')
            time.sleep(1)


def connect():
    for _ in range(60):
        try:
            return psycopg.connect(setting('DATABASE_URL'), connect_timeout=5)
        except psycopg.OperationalError:
            time.sleep(1)
    raise SystemExit('Could not connect to the database.')


def save_records():
    """Step 1: confirmed enrollment, attendance and payment, saved the way the app saves them."""
    tag = uuid.uuid4().hex[:6]
    today = datetime.now(ZoneInfo('Asia/Beirut')).date()
    with connect() as conn:
        staff = conn.execute('''SELECT s.id, s.center_id FROM staff_credentials c
                                  JOIN staff s ON s.center_id = c.center_id AND s.id = c.staff_id
                                 WHERE c.login_name = %s''', (setting('OWNER_USERNAME'),)).fetchone()
        if staff is None:
            raise SystemExit('The manager account does not exist. Was the website started with compose.restart.yaml?')
        ids = {'staff': staff[0], 'center': staff[1]}
        # A class with one lesson tomorrow at 16:00 (center time), so the form can enroll into it.
        ids['class'] = conn.execute('''INSERT INTO classes (center_id, name, subject, level, max_enrollment,
                                              weekday, start_time, end_time, start_date)
                                       VALUES (%s, %s, 'Math', 'Grade 9', 10, %s, '16:00', '17:30', %s) RETURNING id''',
                                    (ids['center'], f'TD-27 Math {tag}', int((today + timedelta(1)).strftime('%w')),
                                     today)).fetchone()[0]
        lesson = datetime.combine(today + timedelta(1), datetime.min.time().replace(hour=16), ZoneInfo('Asia/Beirut'))
        ids['occurrence'] = conn.execute('''INSERT INTO class_occurrences (center_id, class_id, starts_at, ends_at)
                                            VALUES (%s, %s, %s, %s) RETURNING id''',
                                         (ids['center'], ids['class'], lesson, lesson + timedelta(minutes=90))).fetchone()[0]

    site = Website(setting('WEB_URL'))
    site.sign_in()
    status, headers, page = site.request('/enrollment', dict(
        csrf=site.csrf('/enrollment'), submission_id=str(uuid.uuid4()), first_name='Rami', last_name=f'Haddad {tag}',
        parent_name=f'Nadine Haddad {tag}', phone='+961 3 123 456', email=f'nadine.{tag}@example.com',
        occurrence_id=str(ids['occurrence']), tuition_amount='150.00', currency='USD', language='fr'))
    found = re.search(r'/enrollments/([0-9a-f-]{36})', headers.get('Location', '') if status in (302, 303) else '')
    if not found:
        raise SystemExit(f'The Enrollment form did not save (status {status}).')
    ids['enrollment'] = uuid.UUID(found.group(1))

    with connect() as conn:
        ids['student'], ids['family'] = conn.execute('''SELECT s.id, s.family_id FROM enrollments e
                                                          JOIN students s ON s.id = e.student_id WHERE e.id = %s''',
                                                     (ids['enrollment'],)).fetchone()
        ids['attendance'] = conn.execute('''INSERT INTO attendance (center_id, occurrence_id, student_id, status,
                                                                    recorded_by, recorded_at)
                                            VALUES (%s, %s, %s, 'present', %s, now()) RETURNING id''',
                                         (ids['center'], ids['occurrence'], ids['student'], ids['staff'])).fetchone()[0]

    first, last = today.replace(day=1), (today.replace(day=28) + timedelta(days=40)).replace(day=1) - timedelta(1)
    steps = [
        ('/enrollments', dict(enrollment_id=str(ids['enrollment']), family_id=str(ids['family']),
                              student_id=str(ids['student']), currency='USD', tuition_amount='150.00')),
        ('/tuition-plans', dict(enrollment_id=str(ids['enrollment']), currency='USD', agreed_amount='150.00',
                                period_start=first.isoformat(), period_end=(last + timedelta(31)).isoformat(),
                                installments=[dict(amount='90.00', currency='USD', due_date=first.replace(day=10).isoformat()),
                                              dict(amount='60.00', currency='USD',
                                                   due_date=(last + timedelta(10)).isoformat())])),
    ]
    for path, body in steps:
        status, answer = billing(ids, path, body)
        if status not in (200, 201):
            raise SystemExit(f'Billing refused {path}: {status} {answer}')
    plan = billing(ids, f'/enrollments/{ids["enrollment"]}/plans')[1]['plans'][0]
    ids['plan'] = uuid.UUID(str(plan['tuition_plan_id']))
    seq = {i['seq_no']: i['installment_id'] for i in plan['installments']}
    status, answer = billing(ids, '/payments', dict(
        submission_id=str(uuid.uuid4()), family_id=str(ids['family']), amount='100.00', currency='USD',
        channel='omt', received_on=(today - timedelta(1)).isoformat(), reference=f'OMT-TD27-{tag}',
        allocations=[dict(installment_id=seq[1], amount='90.00'), dict(installment_id=seq[2], amount='10.00')]))
    if status != 201:
        raise SystemExit(f'Billing refused the payment: {status} {answer}')
    ids['payment'] = uuid.UUID(str(answer['payment']['id']))
    ids['as_of'] = today.isoformat()
    return ids, site


def flatten(prefix, value, out):
    if isinstance(value, dict):
        for k in sorted(value):
            flatten(f'{prefix}.{k}', value[k], out)
    elif isinstance(value, list):
        for n, item in enumerate(value):
            flatten(f'{prefix}[{n}]', item, out)
    else:
        out[prefix] = value


def reopen(ids, site):
    """Step 2: every field of every record, from the database and from the app's own pages and API."""
    fields = {}
    with connect() as conn:
        for label, table, key in TABLES:
            column = WHERE.get(table, 'id')
            rows = conn.execute(f'SELECT to_jsonb(t) FROM {table} t WHERE {column} = %s ORDER BY 1::text',
                                (ids[key],)).fetchall()
            rows = sorted((r[0] for r in rows), key=lambda r: (r.get('seq_no', 0), str(r.get('id'))))
            if not rows:
                raise SystemExit(f'No {label} row found.')
            flatten(f'database {label}', rows if len(rows) > 1 else rows[0], fields)

    status, _, page = site.request(f'/enrollments/{ids["enrollment"]}')
    if status in (302, 303):                       # signed out by the restart: sign in again, like a user would
        site.sign_in()
        status, _, page = site.request(f'/enrollments/{ids["enrollment"]}')
    card = re.search(r'<section class="card">(.*?)</section>', page, re.S)
    fields['website enrollment page.status'] = status
    for n, line in enumerate(re.findall(r'<p[^>]*>(.*?)</p>', card.group(1) if card else '', re.S)):
        fields[f'website enrollment page.line {n + 1}'] = re.sub(r'<[^>]+>', '', line).strip()

    for label, path in (('billing payment receipt', f'/payments/{ids["payment"]}'),
                        ('billing tuition plan', f'/enrollments/{ids["enrollment"]}/plans'),
                        ('billing family balance', f'/families/{ids["family"]}/balance?as_of={ids["as_of"]}')):
        status, answer = billing(ids, path)
        fields[f'{label}.status'] = status
        flatten(label, answer, fields)
    return fields


def compare(before, after):
    missing = sorted(set(before) ^ set(after))
    changed = [(k, before[k], after[k]) for k in sorted(set(before) & set(after)) if before[k] != after[k]]
    return missing, changed


def restart(commands):
    for command in commands:
        print('  $ ' + (command if isinstance(command, str) else ' '.join(command)))
        result = subprocess.run(command, shell=isinstance(command, str))
        if result.returncode != 0:
            raise SystemExit(f'Restart command failed (exit {result.returncode}).')
    time.sleep(2)
    wait_until_ready()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--restart', action='append', metavar='COMMAND',
                        help='custom restart command (one round each); default: the two Docker rounds')
    args = parser.parse_args()
    rounds = [(f'custom restart {n + 1}', [c]) for n, c in enumerate(args.restart)] if args.restart else DEFAULT_ROUNDS

    print('TD-27 restart persistence test (NF-2, TN-2)\n')
    wait_until_ready()
    ids, site = save_records()
    before = reopen(ids, site)
    print(f'Saved: enrollment {ids["enrollment"]}, attendance {ids["attendance"]}, payment {ids["payment"]}')
    print(f'Recorded {len(before)} fields before restarting.\n')

    failed = False
    for name, commands in rounds:
        print(f'Restart: {name}')
        restart(commands)
        after = reopen(ids, site)
        missing, changed = compare(before, after)
        for key in missing:
            print(f'  MISSING  {key}')
        for key, old, new in changed:
            print(f'  CHANGED  {key}: {old!r} -> {new!r}')
        if missing or changed:
            failed = True
            print(f'  FAILED: {len(missing) + len(changed)} of {len(before)} fields differ\n')
        else:
            print(f'  OK: all {len(before)} fields match their pre-restart values\n')

    groups = sorted({k.split('.')[0].split('[')[0] for k in before})
    print('Checked: ' + ', '.join(groups))
    print('RESULT: ' + ('FAILED' if failed else 'PASSED - saved data survives restarts'))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
