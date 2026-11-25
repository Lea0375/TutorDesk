"""Run the same build/test checks locally and in GitHub Actions."""
import os
from pathlib import Path
import subprocess
import sys
import psycopg
from dotenv import load_dotenv

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT


def run(*args):
    subprocess.run([sys.executable,*args],cwd=ROOT,check=True)


def main():
    load_dotenv(ROOT/'.env')
    url=os.getenv('DATABASE_URL')
    if not url:
        raise SystemExit('Set DATABASE_URL to a disposable TEST database. These checks are not for the shared dev database.')
    run('-m','pytest','tests','-q','--junitxml=test-results/foundation.xml')
    for name in ('td3_acceptance.sql','td4_acceptance.sql','td9_acceptance.sql','td10_acceptance.sql','td16_acceptance.sql','td17_acceptance.sql'):
        path=BASE/'db/tests'/name
        if not path.exists():
            print('Not in this branch: '+name,flush=True)
            continue
        with psycopg.connect(url,autocommit=True) as conn:
            conn.execute(path.read_text())
        print('PASS '+name,flush=True)
    for task, pattern in (('td8','test_demo.py'),('td9','test_td9.py'),('td10','test_concurrency.py')):
        folder=BASE/task
        if (folder/pattern).exists():
            run('-m','unittest','discover','-s',str(folder),'-p',pattern,'-v')
    print('All available checks passed.',flush=True)


if __name__=='__main__':
    main()
