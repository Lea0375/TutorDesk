"""TD-17 read-only reconciliation, using the same transaction lock as each save."""
from flask import abort, current_app, g, jsonify, url_for
from .center_routes import bp, require_roles
from .recovery_store import RecoveryStore


@bp.get('/api/submissions/<kind>/<uuid:submission>')
def reconcile_submission(kind, submission):
    if kind == 'class':
        require_roles('owner_manager')
    elif kind == 'enrollment':
        require_roles('owner_manager', 'attendance_staff')
    else:
        abort(404)
    factory = current_app.config.get('RECOVERY_STORE_FACTORY', RecoveryStore)
    result = factory(current_app.config['DATABASE_URL'], g.staff['center_id']).reconcile(kind, submission)
    destination = None
    if result['state'] == 'saved':
        endpoint = 'center.class_detail' if kind == 'class' else 'center.enrollment_receipt'
        destination = url_for(endpoint, identity=result['record_id'])
    return jsonify(state=result['state'], url=destination, retry_allowed=result['state'] == 'retry')
