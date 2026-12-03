"""Create the first manager account from environment settings, once.

For hosts without a shell (Render's free plan has none), so `flask create-owner`
cannot be typed there. Runs on every start but only creates the account if that
username does not exist yet. Does nothing when the settings are absent.

  TUTORDESK_OWNER_USERNAME   e.g. maya
  TUTORDESK_OWNER_PASSWORD   12-256 characters, kept private in the host's settings
  TUTORDESK_OWNER_NAME       optional, default "Center Manager"
  TUTORDESK_OWNER_EMAIL      optional, default "<username>@example.invalid"
  TUTORDESK_CENTER_NAME      optional, default "TutorDesk Center"
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from werkzeug.security import generate_password_hash  # noqa: E402
from tutordesk_app.auth import USERNAME  # noqa: E402
from tutordesk_app.auth_store import StaffRepository  # noqa: E402


def main():
    if os.getenv('IDENTITY_URL'):
        print('Owner bootstrap skipped: accounts are managed by Identity.')
        return
    url = os.getenv('DATABASE_URL')
    username = (os.getenv('TUTORDESK_OWNER_USERNAME') or '').strip().lower()
    password = os.getenv('TUTORDESK_OWNER_PASSWORD') or ''
    if not url or not username:
        print('Owner bootstrap skipped: no TUTORDESK_OWNER_USERNAME set.')
        return
    if not USERNAME.fullmatch(username) or not 12 <= len(password) <= 256:
        raise SystemExit('Owner bootstrap: invalid username, or password not 12-256 characters.')
    repo = StaffRepository(url)
    with repo.connect() as conn:
        exists = conn.execute('SELECT 1 FROM staff_credentials WHERE login_name=%s', (username,)).fetchone()
    if exists:
        print('Owner bootstrap: account already exists, nothing changed.')
        return
    _, center = repo.bootstrap_owner(os.getenv('TUTORDESK_OWNER_NAME') or 'Center Manager',
                                     os.getenv('TUTORDESK_OWNER_EMAIL') or f'{username}@example.invalid',
                                     username, generate_password_hash(password),
                                     center_name=os.getenv('TUTORDESK_CENTER_NAME') or 'TutorDesk Center')
    print('Owner bootstrap: manager account created.')


if __name__ == '__main__':
    main()
