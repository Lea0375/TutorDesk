"""PostgreSQL-backed staff identities, sessions and center-scoped administration."""
from hashlib import sha256
from uuid import UUID
import psycopg
from ..database import connect
from psycopg.rows import dict_row

ROLES = {'owner_manager':'Owner/Manager', 'attendance_staff':'Attendance staff', 'billing_staff':'Billing staff'}


def token_digest(token):
    return sha256(token.encode()).hexdigest()


class StaffRepository:
    def __init__(self, url):
        self.url = url

    def connect(self):
        return connect(self.url, row_factory=dict_row, connect_timeout=5)

    def credential(self, username):
        # Global, unique login identity is resolved BEFORE a center is known.
        with self.connect() as conn:
            return conn.execute('''SELECT st.id,st.center_id,st.full_name,st.access_role,st.auth_version,
                       st.is_active,cr.password_hash
                FROM staff_credentials cr JOIN staff st ON st.center_id=cr.center_id AND st.id=cr.staff_id
                WHERE cr.login_name=%s''',(username,)).fetchone()

    def start_session(self, user, token):
        with self.connect() as conn:
            row = conn.execute('''INSERT INTO staff_sessions(center_id,staff_id,token_hash,auth_version,expires_at)
                SELECT st.center_id,st.id,%s,st.auth_version,now()+interval '8 hours'
                FROM staff st WHERE st.center_id=%s AND st.id=%s AND st.is_active
                  AND st.access_role IS NOT NULL AND st.auth_version=%s RETURNING id''',
                (token_digest(token),user['center_id'],user['id'],user['auth_version'])).fetchone()
            return row is not None

    def resolve(self, token):
        with self.connect() as conn:
            return conn.execute('''SELECT st.id,st.center_id,st.full_name,st.email,st.access_role,
                       st.auth_version,(st.role='owner') AS is_center_owner,ce.name AS center_name
                FROM staff_sessions se
                JOIN staff st ON st.center_id=se.center_id AND st.id=se.staff_id
                JOIN centers ce ON ce.id=st.center_id
                WHERE se.token_hash=%s AND se.expires_at>now() AND st.is_active
                  AND st.access_role IS NOT NULL AND se.auth_version=st.auth_version''',
                (token_digest(token),)).fetchone()

    def revoke(self, token):
        with self.connect() as conn:
            conn.execute('DELETE FROM staff_sessions WHERE token_hash=%s',(token_digest(token),))

    def list_staff(self, center):
        with self.connect() as conn:
            return conn.execute('''SELECT st.id,st.full_name,st.email,st.access_role,st.is_active,
                    cr.login_name FROM staff st LEFT JOIN staff_credentials cr
                    ON cr.center_id=st.center_id AND cr.staff_id=st.id
                WHERE st.center_id=%s ORDER BY st.full_name,st.id''',(center,)).fetchall()

    @staticmethod
    def authorize(conn, actor):
        # Serialize role administration for this center, including last-owner checks.
        conn.execute('SELECT id FROM centers WHERE id=%s FOR UPDATE',(actor['center_id'],)).fetchone()
        row = conn.execute('''SELECT id FROM staff WHERE center_id=%s AND id=%s
            AND is_active AND access_role='owner_manager' AND auth_version=%s FOR UPDATE''',
            (actor['center_id'],actor['id'],actor['auth_version'])).fetchone()
        if row is None:
            raise PermissionError('Owner access is required.')

    def create_staff(self, actor, details):
        with self.connect() as conn:
            self.authorize(conn,actor)
            identity = conn.execute('''INSERT INTO staff(center_id,full_name,email,role,access_role)
                VALUES(%s,%s,%s,'staff',%s) RETURNING id''',
                (actor['center_id'],details['full_name'],details['email'],details['access_role'])).fetchone()['id']
            conn.execute('''INSERT INTO staff_credentials(center_id,staff_id,login_name,password_hash)
                VALUES(%s,%s,%s,%s)''',(actor['center_id'],identity,details['username'],details['password_hash']))
            return identity

    def assign_role(self, actor, target, role):
        with self.connect() as conn:
            self.authorize(conn,actor)
            row = conn.execute('''SELECT id,access_role,is_active FROM staff
                WHERE center_id=%s AND id=%s FOR UPDATE''',(actor['center_id'],target)).fetchone()
            if row is None:
                raise LookupError('Staff member is not available in your center.')
            if row['is_active'] and row['access_role']=='owner_manager' and role!='owner_manager':
                count = conn.execute("SELECT count(*) AS n FROM staff st WHERE st.center_id=%s AND st.is_active AND st.access_role='owner_manager' AND (EXISTS(SELECT 1 FROM staff_credentials cr WHERE cr.center_id=st.center_id AND cr.staff_id=st.id) OR EXISTS(SELECT 1 FROM owner_center_access a WHERE a.target_staff_id=st.id))",
                                     (actor['center_id'],)).fetchone()['n']
                if count <= 1:
                    raise ValueError('Keep at least one active Owner/Manager for this center.')
            conn.execute('UPDATE staff SET access_role=%s WHERE center_id=%s AND id=%s',
                         (role,actor['center_id'],target))

    def bootstrap_owner(self, name, email, username, password_hash, center_id=None, center_name=None):
        # Trusted operator CLI only. No public owner-registration route exists.
        with self.connect() as conn:
            if center_id:
                center = conn.execute('SELECT id FROM centers WHERE id=%s',(center_id,)).fetchone()
                if center is None:
                    raise ValueError('Center was not found.')
            else:
                center_id = conn.execute('INSERT INTO centers(name) VALUES(%s) RETURNING id',
                                         (center_name,)).fetchone()['id']
            identity = conn.execute('''INSERT INTO staff(center_id,full_name,email,role,access_role)
                VALUES(%s,%s,%s,'owner','owner_manager') RETURNING id''',(center_id,name,email)).fetchone()['id']
            conn.execute('''INSERT INTO staff_credentials(center_id,staff_id,login_name,password_hash)
                VALUES(%s,%s,%s,%s)''',(center_id,identity,username,password_hash))
            return identity,center_id
