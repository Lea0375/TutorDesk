from ..database import connect
from psycopg.rows import dict_row
from .auth_store import StaffRepository, token_digest

class FamilyAuthRepository:
    def __init__(self, url):
        self.url = url

    def connect(self):
        return connect(self.url, row_factory=dict_row, connect_timeout=5)

    def credential(self, login_name):
        with self.connect() as conn:
            return conn.execute('SELECT * FROM family_accounts WHERE login_name=%s', (login_name,)).fetchone()

    def start_session(self, user, token):
        with self.connect() as conn:
            return conn.execute('''INSERT INTO family_sessions(center_id,account_id,token_hash,auth_version,expires_at)
                SELECT center_id,id,%s,auth_version,now()+interval '8 hours' FROM family_accounts
                WHERE id=%s AND center_id=%s AND is_active AND auth_version=%s RETURNING id''',
                (token_digest(token),user['id'],user['center_id'],user['auth_version'])).fetchone() is not None

    def resolve(self, token):
        with self.connect() as conn:
            return conn.execute('''SELECT a.id,a.center_id,a.family_id,a.auth_version,f.parent_name,c.name AS center_name
                FROM family_sessions s JOIN family_accounts a ON a.center_id=s.center_id AND a.id=s.account_id
                JOIN family_directory f ON f.center_id=a.center_id AND f.id=a.family_id
                JOIN centers c ON c.id=a.center_id
                WHERE s.token_hash=%s AND s.expires_at>now() AND a.is_active AND a.auth_version=s.auth_version''',
                (token_digest(token),)).fetchone()

    def revoke(self, token):
        with self.connect() as conn:
            conn.execute('DELETE FROM family_sessions WHERE token_hash=%s',(token_digest(token),))

    def family(self, center, identity):
        with self.connect() as conn:
            return conn.execute('SELECT id,parent_name FROM family_directory WHERE center_id=%s AND id=%s',
                                (center,identity)).fetchone()

    def provision(self, actor, identity, login_name, password_hash):
        with self.connect() as conn:
            StaffRepository.authorize(conn, actor)
            family=conn.execute('SELECT id FROM family_directory WHERE center_id=%s AND id=%s FOR UPDATE',
                                (actor['center_id'],identity)).fetchone()
            if family is None:
                raise LookupError
            conn.execute('''INSERT INTO family_accounts(center_id,family_id,login_name,password_hash)
                VALUES(%s,%s,%s,%s) ON CONFLICT(center_id,family_id) DO UPDATE
                SET login_name=excluded.login_name,password_hash=excluded.password_hash,is_active=TRUE''',
                (actor['center_id'],identity,login_name,password_hash))
