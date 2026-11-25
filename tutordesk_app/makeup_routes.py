"""TD-16 inherits sign-in, center scoping, CSRF and private responses from TD-5."""
from uuid import UUID
import psycopg
from flask import abort, current_app, g, redirect, render_template, request, url_for
from .center_routes import bp, require_roles
from .makeup_store import MakeupStore


def store():
    factory = current_app.config.get('MAKEUP_STORE_FACTORY', MakeupStore)
    return factory(current_app.config['DATABASE_URL'], g.staff['center_id'])


@bp.get('/makeups')
def makeups():
    require_roles('owner_manager', 'attendance_staff')
    return render_template('makeups.html', absences=store().absences())


@bp.route('/makeups/absence/<uuid:identity>', methods=['GET', 'POST'])
def makeup_booking(identity):
    require_roles('owner_manager', 'attendance_staff')
    db = store()
    details = db.details(identity)
    if details is None:
        abort(404)
    error = None
    if request.method == 'POST':
        try:
            raw = request.form.get('occurrence_id', '').strip()
            destination = UUID(raw) if raw else None
            result = db.book(identity, destination)
            return redirect(url_for('center.makeup_booking', identity=identity, result=result['outcome']))
        except ValueError:
            error = 'Choose a valid occurrence.'
        except psycopg.errors.NoDataFound:
            abort(404)
        except psycopg.errors.InvalidParameterValue:
            error = 'Choose a compatible upcoming occurrence. Nothing was booked.'
    result = request.args.get('result')
    messages = {'booked': 'Makeup booked and linked to this absence.',
                'pending': 'Makeup pending. No seat has been reserved. Choose an available session when one opens.',
                'existing': 'This absence already has a booked or completed makeup. The existing record is shown below.'}
    return render_template('makeup_booking.html', **details, error=error,
                           message=messages.get(result)), 422 if error else 200
