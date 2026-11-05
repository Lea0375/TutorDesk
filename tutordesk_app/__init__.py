"""Flask app factory. Feature modules can be registered here as blueprints."""
import os
from datetime import timedelta
from flask import Flask, jsonify, render_template, request
import psycopg
from werkzeug.exceptions import HTTPException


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
    )
    if test_config:
        app.config.update(test_config)

    if app.testing and not app.secret_key:
        app.secret_key='test-only-session-key'
    if app.secret_key and not app.testing and len(app.secret_key) < 32:
        raise ValueError('Configure a private TUTORDESK_SECRET_KEY of at least 32 random characters.')
    from .auth_store import StaffRepository
    from .auth import init_auth
    app.extensions['staff_repository']=app.config.get('AUTH_REPOSITORY') or StaffRepository(app.config['DATABASE_URL'])
    init_auth(app)
    from .center_routes import init_center_routes
    init_center_routes(app)

    @app.errorhandler(HTTPException)
    def friendly_error(error):
        # Staff see a readable page; API callers keep JSON. Redirects pass through.
        if error.code is None or error.code < 400:
            return error
        if request.path.startswith('/api/'):
            return jsonify(error=error.description), error.code
        return render_template('error.html', code=error.code), error.code

    @app.get('/')
    def home():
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
