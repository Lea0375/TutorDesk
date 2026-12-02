"""TD-14 lesson roster and TD-15 attendance history pages (Michael).

Registered on TD-5's `center` blueprint, so these pages inherit sign-in, center scoping,
the rejection of browser-supplied center ids, and CSRF checks on POST.

  /attendance                          lessons around today, with how many are marked
  /attendance/<occurrence>             the roster: Present / Absent / Unmarked (FR-5, EX-3.1)
  /students/<student>/attendance       one student's history with makeup status (FR-7)
"""
from datetime import datetime
from itertools import groupby
from uuid import UUID
from zoneinfo import ZoneInfo
from flask import abort, current_app, g, redirect, render_template, request, url_for
from .attendance_store import STATUSES, AttendanceStore, RosterError
from .center_routes import bp, require_roles
from .class_routes import store as class_store

# UC-3: "the staff member has attendance permission". Billing staff do not.
ATTENDANCE_ROLES = ('owner_manager', 'attendance_staff')


def store():
    factory = current_app.config.get('ATTENDANCE_STORE_FACTORY', AttendanceStore)
    return factory(current_app.config['DATABASE_URL'], g.staff['center_id'])


@bp.get('/attendance')
def attendance():
    require_roles(*ATTENDANCE_ROLES)
    sessions = store().sessions()
    days = [(day, list(items)) for day, items in groupby(sessions, key=lambda s: s['lesson_date'])]
    zone = ZoneInfo(sessions[0]['timezone']) if sessions else ZoneInfo('Asia/Beirut')
    return render_template('attendance.html', days=days, today=datetime.now(zone).date())


@bp.route('/attendance/<uuid:occurrence>', methods=['GET', 'POST'])
def roster(occurrence):
    require_roles(*ATTENDANCE_ROLES)
    db = store()
    data = db.lesson(occurrence)
    if data is None:
        abort(404)
    if request.method == 'POST':
        marks = {}
        for key, value in request.form.items():
            if key.startswith('status_'):
                try:
                    marks[UUID(key[len('status_'):])] = value
                except ValueError:
                    abort(400)
        try:
            counts = db.save(occurrence, marks, g.staff['id'])
        except LookupError:
            abort(404)
        except RosterError:
            return render_template('attendance_roster.html', **data, error=True, statuses=STATUSES), 422
        return redirect(url_for('center.roster', occurrence=occurrence, saved=1, kept=counts['locked_kept']))
    return render_template('attendance_roster.html', **data, error=False, statuses=STATUSES,
                           saved=request.args.get('saved') == '1',
                           kept=request.args.get('kept', '0') not in ('', '0'))


@bp.post('/attendance/practice')
def practice_roster():
    """TD-32: the owner opens a fresh 20-student practice roster for a usability tester."""
    require_roles('owner_manager')
    lesson = store().practice_roster(class_store())
    if lesson is None:
        abort(404)
    return redirect(url_for('center.roster', occurrence=lesson))


@bp.get('/students/<uuid:student>/attendance')
def student_history(student):
    require_roles(*ATTENDANCE_ROLES)
    data = store().history(student)
    if data is None:
        abort(404)
    return render_template('attendance_history.html', **data)
