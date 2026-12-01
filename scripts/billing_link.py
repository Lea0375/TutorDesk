"""Connect the website's data to the Billing service (TD-24 and the demo).

  python scripts/billing_link.py sync
      Registers every confirmed enrollment of the website in Billing (family,
      student, agreed fee and currency). Safe to run again: Billing ignores
      enrollments it already has.

  python scripts/billing_link.py demo "Family name"
      Gives that family the spec's TC-6.1 example in Billing, relative to today:
      a USD 100 plan = USD 60 due 2 days ago + USD 40 due in 14 days, and a USD 30
      Whish payment on the first. The Overdue page then shows USD 30 overdue.
      The family needs a confirmed USD enrollment (run `sync` first).

Needs three environment variables:
  DATABASE_URL          the website's database (on Render: its *External* URL)
  BILLING_URL           e.g. https://tutordesk-billing.onrender.com
  TUTORDESK_JWT_SECRET  the same secret both services use
Nothing here prints secrets or connection strings.
"""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from tutordesk_app.billing_client import service_token  # noqa: E402


def settings():
    values = {k: os.getenv(k, '').strip() for k in ('DATABASE_URL', 'BILLING_URL', 'TUTORDESK_JWT_SECRET')}
    missing = [k for k, v in values.items() if not v]
    if missing:
        sys.exit('Missing environment variable(s): ' + ', '.join(missing))
    if len(values['TUTORDESK_JWT_SECRET']) < 32:
        sys.exit('TUTORDESK_JWT_SECRET must be at least 32 characters.')
    return values


def call(cfg, center_id, method, path, body=None):
    """One Billing request as a manager of this center. Returns (status, JSON)."""
    token = service_token({'id': 'billing-link-script', 'center_id': center_id, 'access_role': 'owner_manager'},
                          cfg['TUTORDESK_JWT_SECRET'])
    data = json.dumps(body).encode() if body is not None else None
    request = Request(cfg['BILLING_URL'].rstrip('/') + path, data=data, method=method,
                      headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    try:
        with urlopen(request, timeout=90) as response:      # free Render services may need a minute to wake
            return response.status, json.loads(response.read() or b'null')
    except HTTPError as error:
        return error.code, json.loads(error.read() or b'null')


def sync(cfg):
    with psycopg.connect(cfg['DATABASE_URL'], row_factory=dict_row) as conn:
        rows = conn.execute('''SELECT e.id, e.center_id, s.family_id, e.student_id,
                                      e.tuition_currency::text AS currency, e.tuition_amount
                                 FROM enrollments e
                                 JOIN students s ON s.center_id = e.center_id AND s.id = e.student_id
                                WHERE e.status = 'confirmed' ORDER BY e.created_at''').fetchall()
    done = 0
    for row in rows:
        status, body = call(cfg, str(row['center_id']), 'POST', '/enrollments', {
            'enrollment_id': str(row['id']), 'family_id': str(row['family_id']),
            'student_id': str(row['student_id']), 'currency': row['currency'],
            'tuition_amount': str(row['tuition_amount'])})
        if status != 201:
            sys.exit(f'Billing refused enrollment {row["id"]} ({status}): {body}')
        done += 1
    print(f'Registered {done} confirmed enrollment(s) in Billing (already known ones were left as they were).')


def demo(cfg, family_name):
    with psycopg.connect(cfg['DATABASE_URL'], row_factory=dict_row) as conn:
        rows = conn.execute('''SELECT f.id AS family_id, f.parent_name, f.center_id, e.id AS enrollment_id, c.timezone
                                 FROM families f
                                 JOIN students s ON s.center_id = f.center_id AND s.family_id = f.id
                                 JOIN enrollments e ON e.center_id = s.center_id AND e.student_id = s.id
                                 JOIN centers c ON c.id = f.center_id
                                WHERE f.parent_name ILIKE %s AND e.status = 'confirmed' AND e.tuition_currency = 'USD'
                                ORDER BY e.created_at''', (f'%{family_name}%',)).fetchall()
    if not rows:
        sys.exit(f'No family matching "{family_name}" with a confirmed USD enrollment.')
    if len({r['family_id'] for r in rows}) > 1:
        sys.exit('Several families match: ' + ', '.join(sorted({r['parent_name'] for r in rows})) + '. Use a longer name.')
    row = rows[0]
    center = str(row['center_id'])
    today = datetime.now(timezone.utc).astimezone(ZoneInfo(row['timezone'] or 'Asia/Beirut')).date()
    status, body = call(cfg, center, 'POST', '/tuition-plans', {
        'enrollment_id': str(row['enrollment_id']), 'currency': 'USD', 'agreed_amount': '100',
        'period_start': str(today.replace(day=1)), 'period_end': str(today + timedelta(days=45)),
        'installments': [{'amount': '60', 'currency': 'USD', 'due_date': str(today - timedelta(days=2))},
                         {'amount': '40', 'currency': 'USD', 'due_date': str(today + timedelta(days=14))}]})
    if status != 201:
        sys.exit(f'Billing refused the plan ({status}): {body}\n'
                 'If the enrollment is unknown to Billing, run "sync" first.')
    status, balance = call(cfg, center, 'GET', f"/families/{row['family_id']}/balance")
    first = next(i for i in balance['installments']
                 if i['enrollment_id'] == str(row['enrollment_id']) and i['seq_no'] == 1)
    status, body = call(cfg, center, 'POST', '/payments', {
        'submission_id': str(uuid4()), 'family_id': str(row['family_id']), 'amount': '30', 'currency': 'USD',
        'channel': 'whish', 'received_on': str(today - timedelta(days=2)), 'reference': 'DEMO',
        'allocations': [{'installment_id': first['installment_id'], 'amount': '30'}]})
    if status not in (200, 201):
        sys.exit(f'Billing refused the payment ({status}): {body}')
    print(f'{row["parent_name"]}: USD 100 plan created, USD 30 paid. The Overdue page now shows USD 30 overdue.')


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == 'sync':
        sync(settings())
    elif len(sys.argv) >= 3 and sys.argv[1] == 'demo':
        demo(settings(), sys.argv[2])
    else:
        sys.exit(__doc__)
