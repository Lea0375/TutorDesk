"""Flask app factory. Feature modules can be registered here as blueprints."""
import os
from datetime import timedelta
from flask import Flask, g, jsonify, redirect, url_for, render_template, request
import psycopg


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE_URL=os.getenv('DATABASE_URL', ''),
        SECRET_KEY=os.getenv('TUTORDESK_SECRET_KEY'),
        SESSION_COOKIE_NAME='tutordesk_session',
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.getenv('TUTORDESK_HTTPS','0') == '1',
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,
        MAX_CONTENT_LENGTH=16384,
        MAINTENANCE_MODE=os.getenv('TUTORDESK_MAINTENANCE','0') == '1',
    )
    if test_config:
        app.config.update(test_config)

    @app.before_request
    def maintenance():
        # Run before auth/session resolution: even GET routes may refresh sessions.
        if app.config['MAINTENANCE_MODE'] and request.endpoint not in ('static','live','ready'):
            response=jsonify(error='TutorDesk is temporarily undergoing maintenance. Please try again shortly.')
            response.status_code=503
            response.headers['Retry-After']='60'
            response.headers['Cache-Control']='no-store'
            return response

    from .service_client import configure_services
    configure_services(app)

    if app.testing and not app.secret_key:
        app.secret_key='test-only-session-key'
    if app.secret_key and not app.testing and len(app.secret_key) < 32:
        raise ValueError('Configure a private TUTORDESK_SECRET_KEY of at least 32 random characters.')
    from .auth_store import StaffRepository
    from .auth import init_auth
    app.extensions['staff_repository']=app.config.get('AUTH_REPOSITORY') or StaffRepository(app.config['DATABASE_URL'])
    init_auth(app)
    from .family_auth import init_family_auth
    init_family_auth(app)
    from .family_portal import init_family_portal
    init_family_portal(app)
    from .permissions import init_permissions
    init_permissions(app)
    from .i18n import init_i18n
    init_i18n(app)
    from .ui import init_ui
    init_ui(app)
    from .accounts import bp as accounts_bp
    app.register_blueprint(accounts_bp)
    from .center_routes import init_center_routes
    from . import family_routes  # noqa: F401  TD-13 pages join the center blueprint
    from . import class_routes  # noqa: F401  TD-6/TD-7 class setup pages join the center blueprint
    from . import makeup_routes  # TD-16 makeup booking
    from . import attendance_routes  # noqa: F401  TD-14 lesson roster, TD-15 attendance history
    from . import recovery_routes  # TD-17 lost save response reconciliation
    from . import overdue_routes  # noqa: F401  TD-24 overdue list, numbers from the Billing service
    from . import plan_routes  # noqa: F401  TD-11/TD-25 tuition plan page, saved through the Billing service
    from . import management_routes
    init_center_routes(app)

    @app.errorhandler(PermissionError)
    def forbidden(_):
        return jsonify(error='Access denied.'),403

    @app.errorhandler(LookupError)
    def missing(_):
        return jsonify(error='Not found.'),404

    @app.get('/')
    def home():
        if g.staff: return redirect(url_for('auth.workspace'))
        if getattr(g,'family',None): return redirect(url_for('family_portal.dashboard'))
        return render_template('home.html')

    @app.get('/health/live')
    def live():
        return jsonify(status='ok')

    @app.get('/health/ready')
    def ready():
        if not app.config['DATABASE_URL']:
            return jsonify(status='unavailable'), 503
        try:
            with psycopg.connect(app.config['DATABASE_URL'], connect_timeout=5) as conn:
                present = conn.execute("SELECT to_regclass('public.centers') IS NOT NULL").fetchone()[0]
                if not present:
                    return jsonify(status='unavailable'), 503
        except psycopg.Error:
            # Do not send credentials, connection strings or SQL details to the browser.
            return jsonify(status='unavailable'), 503
        return jsonify(status='ready')

    return app

