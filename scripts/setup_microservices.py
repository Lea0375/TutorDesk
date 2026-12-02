"""Create private local demo settings; preserve an existing .env."""
import os
from pathlib import Path
import secrets


def main():
    root=Path(__file__).resolve().parents[1];path=root/'.env'
    settings={
        'DEMO_DATABASE_PASSWORD':secrets.token_hex(24),
        'TUTORDESK_SECRET_KEY':secrets.token_hex(32),
        'TUTORDESK_JWT_SECRET':secrets.token_hex(32),
        'TUTORDESK_DEMO_PASSWORD':secrets.token_urlsafe(18),
    }
    # Never overwrite existing developer or deployment values.
    existing=path.read_text() if path.exists() else ''
    keys={line.split('=',1)[0].strip() for line in existing.splitlines() if '=' in line}
    fd=os.open(path,os.O_WRONLY|os.O_APPEND|os.O_CREAT,0o600)
    with os.fdopen(fd,'a') as handle:
        handle.write('\n'+''.join(f'{k}={v}\n' for k,v in settings.items() if k not in keys))
    os.chmod(path,0o600)
    print('Private demo settings prepared in .env. Keep this file out of GitHub.')
    print('Read TUTORDESK_DEMO_PASSWORD locally when signing in; the script does not print it.')


if __name__=='__main__':main()
