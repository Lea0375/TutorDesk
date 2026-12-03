"""Account lifecycle and explicitly granted center contexts. Never returns passwords."""
from datetime import datetime, timezone
from hashlib import sha256
import secrets
from uuid import UUID, uuid4
import psycopg
from ..database import connect
from psycopg.rows import dict_row
from werkzeug.security import check_password_hash, generate_password_hash

class AccountStore:
    def __init__(self,url):self.url=url
    def connect(self):return connect(self.url,row_factory=dict_row,connect_timeout=5)
    def context(self,principal,target=None):
        if not principal:return None
        if not target or str(principal['id'])==str(target):return principal
        if principal['access_role']!='owner_manager':raise PermissionError
        with self.connect() as conn:
            row=conn.execute('''SELECT s.id,s.center_id,s.full_name,s.email,s.access_role,s.auth_version,c.name AS center_name FROM owner_center_access a JOIN staff s ON s.id=a.target_staff_id JOIN centers c ON c.id=s.center_id WHERE a.owner_staff_id=%s AND s.id=%s AND s.is_active AND s.access_role='owner_manager' ''',(principal['id'],target)).fetchone()
        if not row:raise PermissionError
        return row
    def centers(self,principal):
        if principal['access_role']!='owner_manager':return [principal]
        with self.connect() as conn:
            return conn.execute('''SELECT s.id,s.center_id,c.name AS center_name FROM staff s JOIN centers c ON c.id=s.center_id WHERE s.is_active AND s.access_role='owner_manager' AND (s.id=%s OR EXISTS(SELECT 1 FROM owner_center_access a WHERE a.owner_staff_id=%s AND a.target_staff_id=s.id)) ORDER BY c.name''',(principal['id'],principal['id'])).fetchall()
    @staticmethod
    def authorize(conn,actor):
        from .auth_store import StaffRepository
        StaffRepository.authorize(conn,actor)
    def create_center(self,principal,name):
        name=name.strip()
        if not name or len(name)>200:raise ValueError('Center name is required (maximum 200 characters).')
        with self.connect() as conn:
            self.authorize(conn,principal)
            if not conn.execute("SELECT 1 FROM staff s WHERE s.id=%s AND (s.role='owner' OR EXISTS(SELECT 1 FROM owner_center_access a WHERE a.owner_staff_id=s.id))",(principal['id'],)).fetchone():raise PermissionError
            existing=conn.execute('''SELECT s.id FROM staff s JOIN centers c ON c.id=s.center_id WHERE lower(c.name)=lower(%s) AND (s.id=%s OR EXISTS(SELECT 1 FROM owner_center_access a WHERE a.owner_staff_id=%s AND a.target_staff_id=s.id)) ORDER BY s.id LIMIT 1''',(name,principal['id'],principal['id'])).fetchone()
            if existing:return existing['id']
            cid=conn.execute('INSERT INTO centers(name) VALUES(%s) RETURNING id',(name,)).fetchone()['id']
            sid=conn.execute("INSERT INTO staff(center_id,full_name,email,role,access_role) VALUES(%s,%s,%s,'owner','owner_manager') RETURNING id",(cid,principal['full_name'],principal['email'])).fetchone()['id']
            conn.execute('INSERT INTO owner_center_access(center_id,owner_staff_id,target_staff_id) VALUES(%s,%s,%s)',(principal['center_id'],principal['id'],sid))
            return sid
    def issue_setup(self,actor,kind,identity,username):
        from .. import USERNAME
        username=username.strip().lower()
        if kind not in ('staff','family') or not USERNAME.fullmatch(username):raise ValueError('Choose a valid sign-in name (3–128 characters).')
        token=secrets.token_urlsafe(32)
        with self.connect() as conn:
            self.authorize(conn,actor)
            if kind=='staff':
                target=conn.execute('SELECT id FROM staff WHERE center_id=%s AND id=%s AND is_active FOR UPDATE',(actor['center_id'],identity)).fetchone()
                if not target:raise LookupError
                # Existing login names cannot be silently reassigned by the invite UI.
                old=conn.execute('SELECT login_name FROM staff_credentials WHERE center_id=%s AND staff_id=%s',(actor['center_id'],identity)).fetchone()
                if old and old['login_name']!=username:raise ValueError('Use the existing sign-in name for password recovery.')
            else:
                target=conn.execute('SELECT id FROM family_directory WHERE center_id=%s AND id=%s FOR UPDATE',(actor['center_id'],identity)).fetchone()
                if not target:raise LookupError
                old=conn.execute('SELECT login_name FROM family_accounts WHERE center_id=%s AND family_id=%s',(actor['center_id'],identity)).fetchone()
                if old and old['login_name']!=username:raise ValueError('Use the existing sign-in name for password recovery.')
            if kind=='staff':
                conflict=conn.execute('SELECT staff_id FROM staff_credentials WHERE login_name=%s',(username,)).fetchone()
                if conflict and str(conflict['staff_id'])!=str(identity):raise ValueError('That sign-in name is already assigned to another staff account.')
            else:
                conflict=conn.execute('SELECT family_id FROM family_accounts WHERE login_name=%s',(username,)).fetchone()
                if conflict and str(conflict['family_id'])!=str(identity):raise ValueError('That sign-in name is already assigned to another family account.')
            # The credential namespace is checked again transactionally on redemption.
            conn.execute('DELETE FROM account_setup_links WHERE kind=%s AND center_id=%s AND subject_id=%s',(kind,actor['center_id'],identity))
            conn.execute("INSERT INTO account_setup_links(token_hash,kind,center_id,subject_id,login_name,issued_by,expires_at) VALUES(%s,%s,%s,%s,%s,%s,now()+interval '24 hours')",(sha256(token.encode()).hexdigest(),kind,actor['center_id'],identity,username,actor['id']))
        return token
    def redeem(self,token,password):
        if not 12<=len(password)<=256:raise ValueError('Choose a password of 12–256 characters.')
        if not isinstance(token,str) or len(token)>128:raise ValueError('This setup link is invalid or expired.')
        digest=generate_password_hash(password)
        with self.connect() as conn:
            row=conn.execute('SELECT * FROM account_setup_links WHERE token_hash=%s AND expires_at>now() FOR UPDATE',(sha256(token.encode()).hexdigest(),)).fetchone()
            if not row:raise ValueError('This setup link is invalid, expired or already used. Ask your center for a new one.')
            issuer=conn.execute("SELECT 1 FROM staff WHERE id=%s AND center_id=%s AND is_active AND access_role='owner_manager'",(row['issued_by'],row['center_id'])).fetchone()
            if not issuer:raise ValueError('This setup link is no longer valid.')
            if row['kind']=='staff':
                if not conn.execute('SELECT 1 FROM staff WHERE id=%s AND center_id=%s AND is_active FOR UPDATE',(row['subject_id'],row['center_id'])).fetchone():raise ValueError('Account is inactive.')
                conn.execute('''INSERT INTO staff_credentials(center_id,staff_id,login_name,password_hash) VALUES(%s,%s,%s,%s) ON CONFLICT(staff_id) DO UPDATE SET password_hash=excluded.password_hash''',(row['center_id'],row['subject_id'],row['login_name'],digest))
                conn.execute('DELETE FROM staff_sessions WHERE staff_id=%s',(row['subject_id'],))
            else:
                if not conn.execute('SELECT 1 FROM family_directory WHERE id=%s AND center_id=%s FOR UPDATE',(row['subject_id'],row['center_id'])).fetchone():raise ValueError('Family is unavailable.')
                conn.execute('''INSERT INTO family_accounts(center_id,family_id,login_name,password_hash) VALUES(%s,%s,%s,%s) ON CONFLICT(center_id,family_id) DO UPDATE SET password_hash=excluded.password_hash,is_active=TRUE''',(row['center_id'],row['subject_id'],row['login_name'],digest))
                conn.execute('DELETE FROM family_sessions WHERE account_id IN (SELECT id FROM family_accounts WHERE center_id=%s AND family_id=%s)',(row['center_id'],row['subject_id']))
            conn.execute('DELETE FROM account_setup_links WHERE token_hash=%s',(row['token_hash'],))
            return row['kind']
    def change_password(self,kind,actor,old,new):
        if kind not in ('staff','family') or not 12<=len(new)<=256:raise ValueError('Choose a password of 12–256 characters.')
        if len(old)>256:raise ValueError('Current password is incorrect.')
        with self.connect() as conn:
            if kind=='staff':
                row=conn.execute('SELECT id,password_hash FROM staff_credentials WHERE staff_id=%s AND center_id=%s FOR UPDATE',(actor['id'],actor['center_id'])).fetchone()
            else:row=conn.execute('SELECT id,password_hash FROM family_accounts WHERE id=%s AND center_id=%s FOR UPDATE',(actor['id'],actor['center_id'])).fetchone()
            if not row or not check_password_hash(row['password_hash'],old):raise ValueError('Current password is incorrect.')
            if check_password_hash(row['password_hash'],new):raise ValueError('Choose a different password.')
            if kind=='staff':
                conn.execute('UPDATE staff_credentials SET password_hash=%s WHERE id=%s',(generate_password_hash(new),row['id']))
                conn.execute('DELETE FROM staff_sessions WHERE staff_id=%s',(actor['id'],))
            else:
                conn.execute('UPDATE family_accounts SET password_hash=%s WHERE id=%s',(generate_password_hash(new),row['id']))
                conn.execute('DELETE FROM family_sessions WHERE account_id=%s',(actor['id'],))
            conn.execute('DELETE FROM account_setup_links WHERE kind=%s AND center_id=%s AND subject_id=%s',(kind,actor['center_id'],actor['id'] if kind=='staff' else actor['family_id']))
    def save_staff(self,actor,identity,values):
        name,email=values.get('full_name','').strip(),values.get('email','').strip()
        active=values.get('is_active')=='1'
        if not name or not email or len(name)>200 or len(email)>254:raise ValueError('Check staff name and email.')
        with self.connect() as conn:
            self.authorize(conn,actor)
            person=conn.execute('SELECT * FROM staff WHERE center_id=%s AND id=%s FOR UPDATE',(actor['center_id'],identity)).fetchone()
            if not person:raise LookupError
            if person['is_active'] and person['access_role']=='owner_manager' and not active:
                # Include passwordless center contexts: those may be an owner's sole access.
                count=conn.execute("SELECT count(*) AS n FROM staff WHERE center_id=%s AND is_active AND access_role='owner_manager'",(actor['center_id'],)).fetchone()['n']
                if count<=1:raise ValueError('Keep at least one active Owner/Manager for this center.')
            conn.execute('UPDATE staff SET full_name=%s,email=%s,is_active=%s WHERE center_id=%s AND id=%s',(name,email,active,actor['center_id'],identity))
            if not active:
                conn.execute("DELETE FROM account_setup_links WHERE kind='staff' AND subject_id=%s",(identity,))
                conn.execute('DELETE FROM staff_sessions WHERE staff_id=%s',(identity,))
    def family_access(self,actor,identity,active):
        with self.connect() as conn:
            self.authorize(conn,actor)
            updated=conn.execute('UPDATE family_accounts SET is_active=%s WHERE center_id=%s AND family_id=%s RETURNING id',(active,actor['center_id'],identity)).fetchone()
            if not updated and active:raise ValueError('Issue a setup link so the family can create its password first.')
            if not active:
                conn.execute('DELETE FROM family_sessions WHERE account_id IN (SELECT id FROM family_accounts WHERE center_id=%s AND family_id=%s)',(actor['center_id'],identity))
                conn.execute("DELETE FROM account_setup_links WHERE kind='family' AND center_id=%s AND subject_id=%s",(actor['center_id'],identity))
    def login_name(self,kind,actor,identity):
        if kind not in ('staff','family'):raise ValueError('Invalid account type.')
        with self.connect() as conn:
            self.authorize(conn,actor)
            if kind=='staff':row=conn.execute('SELECT login_name FROM staff_credentials WHERE center_id=%s AND staff_id=%s',(actor['center_id'],identity)).fetchone()
            else:row=conn.execute('SELECT login_name FROM family_accounts WHERE center_id=%s AND family_id=%s',(actor['center_id'],identity)).fetchone()
            return row['login_name'] if row else ''
