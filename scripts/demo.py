"""Local UI demo with no Docker: embedded PostgreSQL, synthetic data, random logins.

    python -m pip install -r requirements-demo.txt
    python scripts/demo.py            # http://127.0.0.1:5000
    python scripts/demo.py --reset    # throw the demo database away and reseed

Everything lives in the git-ignored .demo folder. All people in the seed are
invented. Never point this at the shared development database or real records.
"""
import argparse
from datetime import date, datetime, time, timedelta
import os
from pathlib import Path
import secrets
import shutil
import sys
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.db_migrate import MIGRATIONS, migrate  # noqa: E402

DEMO = Path(os.getenv('TUTORDESK_DEMO_DIR', ROOT / '.demo'))
BEIRUT = ZoneInfo('Asia/Beirut')

# name, subject, level, bac_track, capacity, day offset from today, start hour, seats taken
CLASSES = [
    ('Maths — Grade 9', 'Mathematics', 'Grade 9', None, 10, 0, 15, 7),
    ('Physics — Bac GS', 'Physics', 'Grade 12', 'general_sciences', 8, 0, 16, 8),
    ('French — Brevet prep', 'French', 'Grade 9', None, 12, 0, 18, 5),
    ('Chemistry — Bac LS', 'Chemistry', 'Grade 12', 'life_sciences', 8, 1, 16, 6),
    ('English conversation', 'English', 'Grade 7', None, 10, 2, 10, 3),
    ('Arabic literature', 'Arabic', 'Grade 10', None, 10, 3, 11, 6),
    ('SAT Maths', 'Mathematics', 'Grade 11', None, 6, 4, 17, 5),
    ('Biology — Bac LS', 'Biology', 'Grade 12', 'life_sciences', 8, 5, 16, 4),
    ('Maths — Grade 6', 'Mathematics', 'Grade 6', None, 10, 6, 14, 4),
]
# parent, phone, email, language, children
FAMILIES = [
    ('Rima Haddad', '+961 70 100 201', 'rima.haddad@example.test', 'fr', ['Karim', 'Yara']),
    ('Georges Khoury', '+961 71 100 202', None, 'fr', ['Maya']),
    ('سمر الحسيني', '+961 76 100 203', None, 'ar', ['Omar']),
    ('Nadine Saab', None, 'nadine.saab@example.test', 'en', ['Lea', 'Tarek']),
    ('Walid Mansour', '+961 03 100 205', 'w.mansour@example.test', 'ar', ['Jad']),
    ('Carla Abi Nader', '+961 70 100 206', None, 'fr', ['Sara']),
    ('حسن فرحات', '+961 71 100 207', None, 'ar', ['Ali', 'Zeina']),
    ('Joelle Tannous', '+961 76 100 208', 'joelle.t@example.test', 'en', ['Marc']),
    ('Fadi Nassar', '+961 03 100 209', None, None, ['Nour']),
    ('Maya Rizk', None, 'maya.rizk@example.test', 'fr', ['Elie', 'Christa']),
    ('Bassam Chehab', '+961 70 100 211', None, 'ar', ['Rami']),
    ('Dalia Karam', '+961 71 100 212', 'dalia.karam@example.test', 'en', ['Tala']),
]
# USD tuition, or LBP for every third enrollment. Allocated share of each installment.
PAYMENT_STORIES = ['paid', 'overdue', 'partial', 'paid', 'current', 'overdue', 'paid', 'current']


def weekday(day):
    return day.isoweekday() % 7  # TD-3 convention: 0 = Sunday


def seed_center(conn, name, classes, families, today):
    center = conn.execute('INSERT INTO centers(name) VALUES(%s) RETURNING id', (name,)).fetchone()['id']
    students = []
    for parent, phone, email, language, children in families:
        family = conn.execute('''INSERT INTO families(center_id,parent_name,phone,email,preferred_language)
            VALUES(%s,%s,%s,%s,%s) RETURNING id''', (center, parent, phone, email, language)).fetchone()['id']
        for child in children:
            last = parent.split()[-1]
            sid = conn.execute('''INSERT INTO students(center_id,family_id,first_name,last_name)
                VALUES(%s,%s,%s,%s) RETURNING id''', (center, family, child, last)).fetchone()['id']
            students.append((sid, family))

    start = today - timedelta(days=42)
    pointer, story = 0, 0
    for label, subject, level, track, capacity, offset, hour, seats in classes:
        day = today + timedelta(days=offset)
        klass = conn.execute('''INSERT INTO classes(center_id,name,subject,level,bac_track,max_enrollment,
                weekday,start_time,end_time,start_date) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
            (center, label, subject, level, track, capacity, weekday(day), time(hour), time(hour + 1, 30), start)
        ).fetchone()['id']
        for week in range(-5, 7):
            when = day + timedelta(weeks=week)
            begins = datetime.combine(when, time(hour), BEIRUT)
            status = 'held' if when < today else 'scheduled'
            if label.startswith('English') and week == 2:
                status = 'cancelled'
            conn.execute('''INSERT INTO class_occurrences(center_id,class_id,starts_at,ends_at,status)
                VALUES(%s,%s,%s,%s,%s)''', (center, klass, begins, begins + timedelta(minutes=90), status))
        for _ in range(seats):
            student, family = students[pointer % len(students)]
            pointer += 1
            lbp = pointer % 3 == 0
            currency, amount = ('LBP', 9000000) if lbp else ('USD', 180)
            enrollment = conn.execute('''INSERT INTO enrollments(center_id,class_id,student_id,tuition_currency,
                    tuition_amount,enrolled_on) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id''',
                (center, klass, student, currency, amount, start)).fetchone()['id']
            plan = conn.execute('''INSERT INTO tuition_plans(center_id,enrollment_id,currency,agreed_amount,
                    period_start,period_end) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id''',
                (center, enrollment, currency, amount, start, start + timedelta(days=120))).fetchone()['id']
            part = amount // 3
            dues = [today - timedelta(days=21), today + timedelta(days=9), today + timedelta(days=39)]
            installments = [conn.execute('''INSERT INTO installments(center_id,tuition_plan_id,seq_no,currency,
                    amount,due_date) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id''',
                (center, plan, seq + 1, currency, part, due)).fetchone()['id']
                for seq, due in enumerate(dues)]
            kind = PAYMENT_STORIES[story % len(PAYMENT_STORIES)]
            story += 1
            paid = {'paid': part, 'current': part, 'partial': part // 2, 'overdue': 0}[kind]
            if paid:
                channel = ('cash', 'whish', 'omt')[story % 3]
                payment = conn.execute('''INSERT INTO payments(center_id,submission_id,family_id,currency,amount,
                        channel,received_on) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
                    (center, uuid4(), family, currency, paid, channel, today - timedelta(days=25))).fetchone()['id']
                conn.execute('''INSERT INTO payment_allocations(center_id,payment_id,installment_id,currency,amount)
                    VALUES(%s,%s,%s,%s,%s)''', (center, payment, installments[0], currency, paid))
    return center


def add_login(conn, center, name, email, username, role, base_role, password):
    from werkzeug.security import generate_password_hash
    staff = conn.execute('''INSERT INTO staff(center_id,full_name,email,role,access_role)
        VALUES(%s,%s,%s,%s,%s) RETURNING id''', (center, name, email, base_role, role)).fetchone()['id']
    conn.execute('''INSERT INTO staff_credentials(center_id,staff_id,login_name,password_hash)
        VALUES(%s,%s,%s,%s)''', (center, staff, username, generate_password_hash(password)))


def seed(url):
    today = datetime.now(BEIRUT).date()
    logins = [('demo.owner', 'Owner/Manager', 'Cedar Hill'), ('demo.attendance', 'Attendance staff', 'Cedar Hill'),
              ('demo.billing', 'Billing staff', 'Cedar Hill'), ('other.owner', 'Owner/Manager', 'Harbor Tutoring')]
    passwords = {username: secrets.token_urlsafe(12) for username, _, _ in logins}
    with psycopg.connect(url, row_factory=dict_row) as conn:
        cedar = seed_center(conn, 'Cedar Hill Learning Center', CLASSES, FAMILIES, today)
        harbor = seed_center(conn, 'Harbor Tutoring', CLASSES[:1],
                             [('Other Center Parent', '+961 70 900 900', None, 'en', ['Isolated', 'Student', 'Test', 'Row',
                                                                                      'Five', 'Six', 'Seven'])], today)
        add_login(conn, cedar, 'Lea Daher', 'lea@example.test', 'demo.owner', 'owner_manager', 'owner', passwords['demo.owner'])
        add_login(conn, cedar, 'Samir Aoun', 'samir@example.test', 'demo.attendance', 'attendance_staff', 'staff', passwords['demo.attendance'])
        add_login(conn, cedar, 'Hala Azar', 'hala@example.test', 'demo.billing', 'billing_staff', 'staff', passwords['demo.billing'])
        add_login(conn, harbor, 'Other Owner', 'other@example.test', 'other.owner', 'owner_manager', 'owner', passwords['other.owner'])
    lines = [f'{username:<18} {passwords[username]:<20} {role} - {center}' for username, role, center in logins]
    (DEMO / 'credentials.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def ensure_timezones(pgserver):
    # The Windows pgserver wheel ships no timezone database, so 'Asia/Beirut' would
    # be unknown. Python's tzdata package holds the same compiled zone files.
    import tzdata
    target = Path(pgserver.__file__).parent / 'pginstall/share/postgresql/timezone'
    if not target.exists():
        shutil.copytree(Path(tzdata.__file__).parent / 'zoneinfo', target,
                        ignore=shutil.ignore_patterns('*.py', '__pycache__', '*.tab', '*.zi', 'leap*', 'iso3166*'))


def apply_migrations(url):
    # The embedded build ships no pgcrypto, and PostgreSQL 16 has gen_random_uuid built in.
    # Only this disposable demo copy drops that line; the delivered SQL is unchanged.
    copy = DEMO / 'migrations'
    shutil.rmtree(copy, ignore_errors=True)
    copy.mkdir(parents=True)
    for path in MIGRATIONS.glob('[0-9]*.sql'):
        source = path.read_text(encoding='utf-8')
        (copy / path.name).write_text(source.replace('CREATE EXTENSION IF NOT EXISTS pgcrypto;', ''), encoding='utf-8')
    migrate(url, directory=copy)


def session_key():
    path = DEMO / 'session_key'
    if not path.exists():
        path.write_text(secrets.token_urlsafe(48), encoding='utf-8')
    return path.read_text(encoding='utf-8').strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--reset', action='store_true', help='delete the demo database and reseed it')
    parser.add_argument('--port', type=int, default=int(os.getenv('PORT', '5000')))
    args = parser.parse_args()
    try:
        import pgserver
    except ImportError:
        raise SystemExit('Run: python -m pip install -r requirements-demo.txt') from None
    if args.reset:
        shutil.rmtree(DEMO, ignore_errors=True)
    DEMO.mkdir(parents=True, exist_ok=True)
    ensure_timezones(pgserver)

    server = pgserver.get_server(DEMO / 'pgdata', cleanup_mode='stop')
    with psycopg.connect(server.get_uri(), autocommit=True) as conn:
        if conn.execute("SELECT 1 FROM pg_database WHERE datname='tutordesk_demo'").fetchone() is None:
            conn.execute('CREATE DATABASE tutordesk_demo')
    url = server.get_uri(database='tutordesk_demo')
    apply_migrations(url)
    with psycopg.connect(url) as conn:
        empty = conn.execute('SELECT count(*) FROM centers').fetchone()[0] == 0
    if empty:
        seed(url)

    os.environ['DATABASE_URL'] = url
    os.environ['TUTORDESK_SECRET_KEY'] = session_key()
    from tutordesk_app import create_app
    print(f'\nTutorDesk demo: http://127.0.0.1:{args.port}\n\nSynthetic demo sign-ins:')
    print((DEMO / 'credentials.txt').read_text(encoding='utf-8'), flush=True)
    create_app().run(host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
