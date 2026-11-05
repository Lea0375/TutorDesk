"""Flask app factory. Feature modules can be registered here as blueprints."""
import os
from flask import Flask, jsonify, render_template
import psycopg


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(DATABASE_URL=os.getenv('DATABASE_URL', ''))
    if test_config:
        app.config.update(test_config)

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
