#!/bin/sh
# Start command for the hosted demo (Render or any Docker host).
# 1. apply new database migrations  2. create the first manager once  3. serve the app
set -e
python scripts/db_migrate.py
python scripts/bootstrap_owner.py
python scripts/bootstrap_demo_access.py
exec python -m gunicorn --bind "0.0.0.0:${PORT:-5000}" --workers 2 --timeout 60 "tutordesk_app:create_app()"
