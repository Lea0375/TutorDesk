"""Quick start: existing DATABASE_URL or a local container, then migrate and serve."""
import os
from pathlib import Path
import subprocess
import sys
import time
from dotenv import load_dotenv
import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.db_migrate import migrate
from scripts.session_key import ensure_session_key


def main():
    load_dotenv(ROOT / '.env')
    try:
        ensure_session_key(ROOT)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    url = os.environ.get('DATABASE_URL')
    if not url:
        try:
            subprocess.run(['docker','compose','-f',str(ROOT/'compose.yaml'),'up','-d','--wait','db'],check=True)
        except (OSError,subprocess.CalledProcessError):
            raise SystemExit('Database startup failed. Use GitHub Codespaces with the supplied devcontainer, or set DATABASE_URL to an existing PostgreSQL server.') from None
        port=os.getenv('POSTGRES_PORT','5432')
        url=f'postgresql://tutordesk:tutordesk_dev_pw@127.0.0.1:{port}/tutordesk_dev'
        os.environ['DATABASE_URL']=url
    for attempt in range(30):
        try:
            with psycopg.connect(url,connect_timeout=2):
                break
        except psycopg.Error:
            if attempt==29:
                raise SystemExit('PostgreSQL is not reachable. Check DATABASE_URL or the database container.') from None
            time.sleep(0.5)
    try:
        migrate(url, td8=os.getenv('TD8_MIGRATION'))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    except psycopg.Error as exc:
        raise SystemExit('Database setup failed (SQLSTATE '+str(exc.sqlstate)+'). Run scripts/db_migrate.py to check the migration selection.') from None
    print('TutorDesk: http://127.0.0.1:5000 · readiness: /health/ready',flush=True)
    subprocess.run([sys.executable,'-m','flask','--app','tutordesk_app','run','--host','0.0.0.0','--port','5000'],
                   cwd=ROOT,check=True)


if __name__=='__main__':
    main()
